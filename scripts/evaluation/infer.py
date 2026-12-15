"""Run the real API and job over a fixture split and record what ATLAS and the baselines answer.

Reads inputs only. Scoring against truth is a separate program in `evaluation/`. To prove that no
truth is read, run it with the directory denied:

    (cd backend && sandbox-exec -p "(version 1)(allow default)(deny file-read* (subpath \\
      \\"$(cd .. && pwd)/evaluation\\"))" .venv/bin/python ../scripts/evaluation/infer.py dev)
"""

import io
import json
import sys
import time
import uuid
from datetime import datetime

import xarray as xr
from atlas_api.config import REPO_ROOT
from atlas_api.main import create_app
from atlas_api.models import AisPoint, Run, Slick
from atlas_api.services.results import recorded
from atlas_api.storage import LocalArtifactStore, run_artifact_key
from atlas_science.artifacts import read_origin_slices
from atlas_science.config import ScientificConfig
from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.interfaces import AisRecord
from baselines import atlas, deterministic, peak_only, spatial
from common import FIXTURES, cases, create_and_load, throwaway_database, write_json
from fastapi.testclient import TestClient
from freeze import require_frozen
from geoalchemy2.shape import to_shape
from pyproj import Transformer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

SEED = 1
# Deterministic numeric artifacts; documents that name the run or the time are excluded.
REPEATABLE = ("origin_slices.nc", "particles.nc", "forward_masks.nc", "contours.geojson",
              "tracks.geojson")


def tracks(session, case_id) -> dict[str, list[AisRecord]]:
    rows = session.execute(select(
        AisPoint.vessel_id, AisPoint.observed_at, func.ST_X(AisPoint.position),
        func.ST_Y(AisPoint.position), AisPoint.sog_knots, AisPoint.cog_degrees,
        AisPoint.source_id, AisPoint.id,
    ).where(AisPoint.case_id == case_id, AisPoint.status == "accepted")
        .order_by(AisPoint.vessel_id, AisPoint.observed_at)).all()
    result: dict[str, list[AisRecord]] = {}
    for vessel, at, lon, lat, sog, cog, source, point in rows:
        result.setdefault(vessel, []).append(
            AisRecord(vessel, at, lon, lat, sog, cog, source, str(point)))
    return result


def investigate(client, ids) -> dict:
    """Admit one run and wait for its job."""
    response = client.post(f"/api/v1/cases/{ids['case']}/runs", json={
        "slick_id": ids["slick"], "forcing_asset_id": ids["forcing"], "seed": SEED})
    if response.status_code == 422 and response.json()["error"]["code"] == "preflight_failed":
        return {"state": "BLOCKED", "reasons": [
            d["field"] for d in response.json()["error"]["details"]]}
    if response.status_code != 202:
        raise RuntimeError(f"{response.status_code}: {response.text}")
    accepted = response.json()
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{accepted['job_id']}").json()
        if job["state"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(0.25)
    seconds = None
    if job["finished_at"] and job["started_at"]:
        seconds = (datetime.fromisoformat(job["finished_at"])
                   - datetime.fromisoformat(job["started_at"])).total_seconds()
    return {"state": job["state"], "error_code": job["error_code"], "run_id": accepted["run_id"],
            "seconds": seconds}


def collect(client, settings, ids, run_id) -> dict:
    api = f"/api/v1/runs/{run_id}"
    get = lambda path: client.get(api + path).json()  # noqa: E731
    store = LocalArtifactStore(settings.artifact_root)
    with Session(client.app.state.engine) as session:
        run = session.get(Run, uuid.UUID(run_id))
        files = recorded(run.summary)
        config = ScientificConfig.model_validate(run.config)
        slick_row = session.get(Slick, run.slick_id)
        slick, observed_at = to_shape(slick_row.geometry), slick_row.observed_at
        reports = tracks(session, run.case_id)
        case_id = run.case_id

    def read(name):
        return store.read(run_artifact_key(case_id, uuid.UUID(run_id), name))

    times, density = read_origin_slices(read("origin_slices.nc"))
    grid = density.grid
    to_grid = Transformer.from_crs("EPSG:4326", grid.crs_proj4, always_xy=True)
    to_xy = lambda lon, lat: to_grid.transform(lon, lat)  # noqa: E731
    back = grid.transformer()

    peaks = []
    for i, moment in enumerate(times):
        values = density.usable(i)
        if values is None:
            continue
        row, column = divmod(int(values.argmax()), grid.nx)
        lon, lat = back.transform(grid.x_centres[column], grid.y_centres[row],
                                  direction="INVERSE")
        peaks.append({"time": moment.strftime("%Y-%m-%dT%H:%M:%SZ"), "lon": float(lon),
                      "lat": float(lat)})

    candidates = [c for c in get("/candidates?limit=200")["items"] if c["vessel_id"]]
    evidence = json.loads(read("ais_evidence.json"))["vessels"]
    forcing = NetcdfForcingProvider(
        (FIXTURES_BY_CASE[ids["case"]] / "forcing.nc").read_bytes()).field
    b1, b2 = spatial(reports, slick, observed_at, times, to_xy, config)
    decision = get("/decision")
    return {
        "decision": decision["decision"],
        "supported": decision["supported"],
        "candidates": [{k: c[k] for k in (
            "vessel_id", "selection", "preliminary_score", "final_score", "peak_fit",
            "support_fit", "forward_median_iou", "peak_time")} for c in candidates],
        "rankings": atlas(candidates, config) | {
            "B1_nearest_at_observation": b1,
            "B2_historical_proximity": b2,
            "B3_deterministic": deterministic(
                forcing, reports, slick, observed_at, to_xy, config, SEED),
            "B4_peak_only": peak_only(evidence),
        },
        "peaks": peaks,
        "contours": json.loads(read("contours.geojson"))["features"],
        "artifact_sha256": {name: files[name]["sha256"] for name in REPEATABLE if name in files},
        "forecast_status": get("/forecast")["status"],
        "integrity": get("/integrity")["status"],
        "package_bytes": files["evidence_package.zip"]["bytes"],
    }


FIXTURES_BY_CASE: dict = {}


def main(split: str) -> None:
    if split not in ("dev", "heldout"):
        raise SystemExit("usage: infer.py dev|heldout")
    frozen = require_frozen() if split == "heldout" else None
    root = REPO_ROOT / "artifacts" / "evaluation" / f"{split}-{uuid.uuid4().hex[:8]}"
    target = REPO_ROOT / "artifacts" / "evaluation" / f"predictions_{split}.json"
    if split == "heldout" and target.exists():
        raise SystemExit(f"{target} exists: held-out inference runs once")
    results = []
    with throwaway_database(f"atlas_eval_{split}") as base:
        settings = base.model_copy(update={"artifact_root": root})
        with TestClient(create_app(settings)) as client:
            for folder in cases(split):
                outcome: dict = {"case": folder.name}
                try:
                    ids = create_and_load(client, folder)
                    FIXTURES_BY_CASE[ids["case"]] = folder
                    outcome |= investigate(client, ids)
                    if outcome["state"] == "SUCCEEDED":
                        outcome |= collect(client, settings, ids, outcome["run_id"])
                        if split == "dev":  # AC06: the same inputs, configuration and seed again
                            again = investigate(client, ids)
                            repeat = collect(client, settings, ids, again["run_id"])
                            outcome["repeat_identical"] = (
                                repeat["artifact_sha256"] == outcome["artifact_sha256"]
                                and repeat["candidates"] == outcome["candidates"]
                                and repeat["decision"] == outcome["decision"])
                except Exception as error:  # recorded, never dropped
                    outcome |= {"state": "HARNESS_ERROR", "error": repr(error)[:500]}
                print(folder.name, outcome["state"], (outcome.get("decision") or {}).get("state"),
                      outcome.get("seconds"), outcome.get("error", ""), flush=True)
                results.append(outcome)
    write_json(target, {"split": split, "seed": SEED, "cases": results,
                        "frozen_at": frozen and frozen["frozen_at"]})
    print(target, "from", FIXTURES / split)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
