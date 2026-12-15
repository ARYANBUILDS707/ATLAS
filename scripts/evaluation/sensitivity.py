"""Bounded sensitivity of the development results (V3 AC08). Truth is not read.

One change at a time from the approved configuration, through the same services as a job. Rank
weights and AIS tolerance radii are already varied inside every run; their flags are recorded.

    (cd backend && uv run python ../scripts/evaluation/sensitivity.py)
"""

import io
import json
import time
import uuid

from atlas_api.config import REPO_ROOT
from atlas_api.main import create_app
from atlas_api.models import Candidate, Run
from atlas_api.services.backtrack import backtrack_stored_case
from atlas_api.services.correlate import correlate_stored_run
from atlas_api.services.forward import forward_stored_run
from atlas_api.services.rank import rank_stored_run
from atlas_api.services.results import recorded
from atlas_api.storage import LocalArtifactStore, run_artifact_key
from atlas_science.config import ScientificConfig
from atlas_science.methodology import approved_config
from atlas_science.preflight import PreflightFailed
from atlas_science.ranking import PreliminaryStatus
from baselines import atlas
from common import RESULTS, cases, create_and_load, throwaway_database, write_json
from fastapi.testclient import TestClient
from shapely.geometry import shape
from sqlalchemy import select
from sqlalchemy.orm import Session

SEED = 1
BASE = approved_config()


def changed(seed: int = SEED, **sections) -> tuple[ScientificConfig, int]:
    data = BASE.model_dump(mode="json")
    for section, values in sections.items():
        data[section] |= values
    return ScientificConfig.model_validate(data), seed


VARIANTS = {
    "baseline": changed(),
    "particles_500": changed(transport={"particles_per_member": 50}),
    "particles_2000": changed(transport={"particles_per_member": 200}),
    "members_20": changed(transport={"members": 20, "particles_per_member": 50}),
    "step_300_s": changed(transport={"integration_step_s": 300}),
    "seed_2": changed(seed=2),
    "seed_3": changed(seed=3),
    "smoothing_1000_m": changed(density={"smoothing_m": 1000}),
}


def run_variant(engine, store, ids, config, seed) -> dict:
    case_id = uuid.UUID(ids["case"])
    started = time.monotonic()
    run_id = backtrack_stored_case(engine, store, case_id, uuid.UUID(ids["slick"]),
                                   uuid.UUID(ids["forcing"]), config, seed)
    correlate_stored_run(engine, store, case_id, run_id)
    if rank_stored_run(engine, store, case_id, run_id) == PreliminaryStatus.AWAITING_FORWARD_TEST:
        forward_stored_run(engine, store, case_id, run_id)
    seconds = time.monotonic() - started
    with Session(engine) as session:
        run = session.get(Run, run_id)
        rows = session.scalars(select(Candidate).where(Candidate.run_id == run_id)).all()
        candidates = [
            {"vessel_id": c.vessel_id, "selection": (c.evidence or {}).get("selection"),
             **{k: getattr(c, k) for k in (
                 "preliminary_score", "final_score", "peak_fit", "forward_median_iou")}}
            for c in rows if c.vessel_id
        ]
        summary, decision = run.summary, run.decision_state
        supported = summary.get("forward", {}).get("supported", [])
        contours = json.load(io.BytesIO(store.read(
            run_artifact_key(case_id, run_id, "contours.geojson"))))["features"]
        assert recorded(summary)
    ranking = atlas(candidates, config)["ATLAS"]
    order = sorted(ranking, key=lambda v: (ranking[v], v), reverse=True)
    wide = [f for f in contours if f["properties"]["level"] == 0.9]
    earliest = min(wide, key=lambda f: f["properties"]["time"]) if wide else None
    return {
        "decision": decision, "supported": supported, "order": order,
        "eligible": sorted(order),
        "rank_flip_within_run": summary.get("ranking", {}).get("rank_flip"),
        "eligibility_instability_within_run":
            summary.get("ranking", {}).get("eligibility_instability"),
        "region_90": earliest, "seconds": round(seconds, 2),
    }


def compare(result: dict, base: dict) -> dict:
    row = {k: result[k] for k in (
        "decision", "supported", "order", "rank_flip_within_run",
        "eligibility_instability_within_run", "seconds")}
    row |= {
        "decision_changed": result["decision"] != base["decision"],
        "leader_changed": result["order"][:1] != base["order"][:1],
        "order_changed": result["order"] != base["order"],
        "eligibility_changed": result["eligible"] != base["eligible"],
    }
    if result["region_90"] and base["region_90"]:
        one, two = shape(result["region_90"]["geometry"]), shape(base["region_90"]["geometry"])
        row["region_90_earliest_iou"] = round(one.intersection(two).area / one.union(two).area, 3)
        row["region_90_earliest_area_km2"] = result["region_90"]["properties"]["area_m2"] / 1e6
    return row


def main() -> None:
    root = REPO_ROOT / "artifacts" / "evaluation" / f"sensitivity-{uuid.uuid4().hex[:8]}"
    results: dict = {}
    failures = []
    with throwaway_database("atlas_eval_sensitivity") as base_settings:
        settings = base_settings.model_copy(update={"artifact_root": root})
        store = LocalArtifactStore(root)
        with TestClient(create_app(settings)) as client:
            for folder in cases("dev"):
                ids = create_and_load(client, folder)
                baseline = None
                for name, (config, seed) in VARIANTS.items():
                    try:
                        result = run_variant(client.app.state.engine, store, ids, config, seed)
                    except PreflightFailed:
                        results.setdefault(folder.name, {})["blocked"] = True
                        break
                    except Exception as error:  # recorded, never dropped
                        failures.append({"case": folder.name, "variant": name,
                                         "error": repr(error)[:400]})
                        continue
                    baseline = baseline or result
                    results.setdefault(folder.name, {})[name] = compare(result, baseline)
                    print(folder.name, name, result["decision"], result["seconds"], flush=True)
    ran = {case: v for case, v in results.items() if "blocked" not in v}
    totals = {
        name: {
            "cases": sum(name in v for v in ran.values()),
            **{key: sum(v.get(name, {}).get(key, False) for v in ran.values()) for key in (
                "decision_changed", "leader_changed", "order_changed", "eligibility_changed")},
            "min_region_90_iou": min((v[name]["region_90_earliest_iou"] for v in ran.values()
                                      if "region_90_earliest_iou" in v.get(name, {})),
                                     default=None),
            "seconds": round(sum(v[name]["seconds"] for v in ran.values() if name in v), 1),
        }
        for name in VARIANTS if name != "baseline"
    }
    write_json(RESULTS / "sensitivity.json", {
        "split": "dev", "variants": list(VARIANTS), "totals": totals, "cases": results,
        "failures": failures,
        "note": "Changes are relative to each case's baseline run. Region IoU compares the 90% "
                "mass region at the earliest slice.",
    })
    print(json.dumps(totals, indent=1), f"\nfailures: {len(failures)}")


if __name__ == "__main__":
    main()
