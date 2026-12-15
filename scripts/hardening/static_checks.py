"""Static integrity checks (final sprint, Phase 5). Reads only; writes docs/evaluation/static_checks.json.

  (cd backend && uv run python ../scripts/hardening/static_checks.py)

Checks: V3 PDF checksum; frozen fixture hashes; pinned model hash; every stored real asset of the
two real cases equals its raw source file; every AIS part of the real cases is loaded into the case
(rows per asset); methodology ID consistency (API, stored runs, reports); artifact store integrity
of stored runs; Git hygiene (no secrets, model binaries or raw datasets would be committed).
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from atlas_api.config import REPO_ROOT, get_settings
from atlas_api.models import AisPoint, Asset, Run
from atlas_api.services.results import recorded
from atlas_api.storage import LocalArtifactStore, run_artifact_key
from atlas_science import sar_model
from atlas_science.validation import METHODOLOGY_ID
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(REPO_ROOT / "scripts"))
from create_real_mc20_case import parts  # noqa: E402

V3_SHA = "76b06ec32d087c35aec123ddd3dba871c435337d8a0f7cbe7d3d00ff57783837"
REAL = {
    "16ea624d-6433-4f24-a44f-1b016af5e8eb": {
        "sar_geotiff": [REPO_ROOT / "data/raw/s1_mc20_20230924_with-noise/sigma0_vv_vh_db.tif"],
        "forcing_nc": [REPO_ROOT / "data/raw/forcing_mc20/atlas_forcing_v2.nc"],
        "ais_csv": REPO_ROOT / "data/raw/ais_mc20/atlas_ais.csv"},
    "7e2b038d-71bc-460e-8237-ffb7aa25c170": {
        "sar_geotiff": [REPO_ROOT / "data/raw/s1_fl_20240816/with-noise/sigma0_vv_vh_db.tif"],
        "forcing_nc": [REPO_ROOT / "data/raw/forcing_fl_20240816/atlas_forcing.nc"],
        "ais_csv": REPO_ROOT / "data/raw/ais_fl_20240816/atlas_ais.csv"},
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    out: dict = {}
    out["v3_pdf"] = {"sha256": sha(REPO_ROOT / "docs/ATLAS_V3_SPECIFICATION.pdf")}
    out["v3_pdf"]["passed"] = out["v3_pdf"]["sha256"] == V3_SHA
    verify = subprocess.run(["uv", "run", "python", "-m", "atlas_evaluation.verify"],
                            cwd=REPO_ROOT / "evaluation", capture_output=True, text=True)
    out["frozen_fixtures"] = {"output": verify.stdout.strip(), "passed": verify.returncode == 0}
    model = Path(get_settings().sar_model_path)
    out["model"] = {"path_in_git": False, "sha256_matches_pin": model.is_file()
                    and sar_model.sha256_file(model) == sar_model.CARD.sha256}
    out["model"]["passed"] = out["model"]["sha256_matches_pin"]

    engine = create_engine(get_settings().database_url)
    real: dict = {}
    with Session(engine) as session:
        for case, sources in REAL.items():
            assets = session.scalars(select(Asset).where(Asset.case_id == case)).all()
            row: dict = {"assets": len(assets)}
            for kind in ("sar_geotiff", "forcing_nc"):
                expected = {sha(p) for p in sources[kind] if p.is_file()}
                stored = {a.sha256 for a in assets if a.kind == kind}
                row[kind] = {"stored": len(stored), "matches_raw": bool(stored) and stored <= expected,
                             "real": all(a.data_mode == "real" for a in assets if a.kind == kind)}
            expected_parts = {hashlib.sha256(p).hexdigest(): p.count(b"\n") - 1
                              for p in parts(sources["ais_csv"])}
            counts = dict(session.execute(
                select(AisPoint.asset_id, func.count()).where(AisPoint.case_id == case)
                .group_by(AisPoint.asset_id)).all())
            ais = [a for a in assets if a.kind == "ais_csv"]
            row["ais_csv"] = {
                "parts_expected": len(expected_parts), "parts_stored": len(ais),
                "every_part_matches_raw": {a.sha256 for a in ais} == set(expected_parts),
                "rows_per_part_loaded": [counts.get(a.id, 0) for a in ais],
                "rows_per_part_in_file": [expected_parts.get(a.sha256) for a in ais],
            }
            row["ais_csv"]["all_rows_loaded"] = (row["ais_csv"]["rows_per_part_loaded"]
                                                 == row["ais_csv"]["rows_per_part_in_file"])
            row["passed"] = (row["sar_geotiff"]["matches_raw"] and row["forcing_nc"]["matches_raw"]
                             and row["ais_csv"]["every_part_matches_raw"]
                             and row["ais_csv"]["all_rows_loaded"])
            real[case] = row
        runs = session.scalars(select(Run)).all()
        ids = {(r.summary or {}).get("forward", {}).get("methodology_id") for r in runs
               if (r.summary or {}).get("forward")}
        store = LocalArtifactStore(get_settings().artifact_root)
        broken = []
        for run in runs:
            for name, meta in recorded(run.summary).items():
                try:
                    content = store.read(run_artifact_key(run.case_id, run.id, name))
                    if hashlib.sha256(content).hexdigest() != meta["sha256"]:
                        broken.append(f"{run.id}/{name}")
                except Exception:  # a missing file counts as broken
                    broken.append(f"{run.id}/{name}")
    out["real_cases"] = real
    out["methodology_ids_in_stored_runs"] = sorted(map(str, ids))
    out["methodology_id_api"] = METHODOLOGY_ID
    out["artifacts"] = {"runs": len(runs), "broken": broken[:20], "broken_count": len(broken),
                        "passed": not broken}
    out["methodology_consistent"] = {"passed": set(out["methodology_ids_in_stored_runs"])
                                     <= {METHODOLOGY_ID}}

    tracked_or_new = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=REPO_ROOT,
        capture_output=True, text=True).stdout.split()
    large = [(p, (REPO_ROOT / p).stat().st_size) for p in tracked_or_new
             if (REPO_ROOT / p).is_file() and (REPO_ROOT / p).stat().st_size > 5_000_000]
    risky = [p for p in tracked_or_new if Path(p).name != ".gitkeep" and (Path(p).name in (".env", ".cdsapirc")
             or p.endswith((".pt", ".pth", ".pem", ".key", ".zip"))
             or p.startswith(("data/raw/", "models/", "artifacts/")))]
    out["git"] = {"files_that_would_be_committed": len(tracked_or_new),
                  "larger_than_5MB": large, "secret_model_or_raw_paths": risky,
                  "total_MB": round(sum((REPO_ROOT / p).stat().st_size for p in tracked_or_new
                                        if (REPO_ROOT / p).is_file()) / 1e6, 1)}
    out["git"]["passed"] = not large and not risky
    target = REPO_ROOT / "docs/evaluation/static_checks.json"
    target.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(out, indent=1, default=str)[:4000])


if __name__ == "__main__":
    main()
