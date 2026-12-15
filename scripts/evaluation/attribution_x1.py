"""Experimental attribution study x1 (final sprint, D120-D122). Truth is NOT read here.

Runs the approved V3 pipeline (same services as a job) under registered configuration variants and
seeds on the fresh x1 splits, and derives multi-seed decision rules. Writes prediction files in the
format of `infer.py`, scored separately by `atlas_evaluation.score_x1`.

    (cd backend && uv run python ../scripts/evaluation/attribution_x1.py x1dev [variant ...])
    (cd backend && uv run python ../scripts/evaluation/attribution_x1.py x1heldout)  # frozen only

Variants (registered before any x1 run; nothing here reads results to choose them):
  A ensemble: members 10/20/40/80 with ~1000 particles in total, or 100 particles per member;
    10 members x 400 particles; stratified (Latin hypercube) member sampling at 10/40/80.
  B forward/grid: 500 m density and footprint grid; 1000 forward particles per hypothesis.
  C/D decision rules on top of each configuration, across seeds 1, 2, 3:
    `consensus`: a lead is supported only if every seed supports it; mostly-unknown -> UNKNOWN;
    `consensus_f20` / `consensus_f30`: and every seed's forward IoU of that vessel >= 0.2 / 0.3.
"""

import io
import json
import sys
import time
import uuid
from itertools import combinations

from atlas_api.config import REPO_ROOT
from atlas_api.main import create_app
from atlas_api.models import Candidate, Run, Slick
from atlas_api.services.backtrack import backtrack_stored_case
from atlas_api.services.correlate import correlate_stored_run
from atlas_api.services.forward import forward_stored_run
from atlas_api.services.rank import rank_stored_run
from atlas_api.storage import LocalArtifactStore, run_artifact_key
from atlas_science.artifacts import read_origin_slices
from atlas_science.config import ScientificConfig
from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.methodology import approved_config
from atlas_science.preflight import PreflightFailed
from atlas_science.ranking import PreliminaryStatus
from atlas_science.uncertainty import member_sampling
from baselines import atlas, deterministic, peak_only, spatial
from common import FIXTURES, cases, create_and_load, throwaway_database, write_json
from fastapi.testclient import TestClient
from geoalchemy2.shape import to_shape
from infer import tracks
from pyproj import Transformer
from shapely.geometry import shape
from sqlalchemy import select
from sqlalchemy.orm import Session

OUT = REPO_ROOT / "artifacts" / "evaluation" / "x1"
SELECTION = REPO_ROOT / "docs" / "evaluation" / "attribution_x1" / "selection.json"
SEEDS = (1, 2, 3)
BASE = approved_config()


def changed(**sections) -> ScientificConfig:
    data = BASE.model_dump(mode="json")
    for section, values in sections.items():
        data[section] |= values
    return ScientificConfig.model_validate(data)


def members(m, p):
    return changed(transport={"members": m, "particles_per_member": p})


VARIANTS = {
    "v3_original": (BASE, "independent"),
    "m20_total1000": (members(20, 50), "independent"),
    "m40_total1000": (members(40, 25), "independent"),
    "m80_total1040": (members(80, 13), "independent"),
    "m40_ppm100": (members(40, 100), "independent"),
    "m80_ppm100": (members(80, 100), "independent"),
    "m10_ppm400": (members(10, 400), "independent"),
    "strat_m10": (BASE, "stratified"),
    "strat_m40_total1000": (members(40, 25), "stratified"),
    "strat_m80_total1040": (members(80, 13), "stratified"),
    "grid500": (changed(density={"grid_cell_m": 500}), "independent"),
    "fwd1000": (changed(forward={"particles_per_hypothesis": 1000}), "independent"),
}
RULES = ("single_seed1", "consensus", "consensus_f20", "consensus_f30")


def run_one(engine, store, ids, config, seed, sampling) -> dict:
    case_id = uuid.UUID(ids["case"])
    started = time.monotonic()
    try:
        with member_sampling(sampling):
            run_id = backtrack_stored_case(engine, store, case_id, uuid.UUID(ids["slick"]),
                                           uuid.UUID(ids["forcing"]), config, seed)
            correlate_stored_run(engine, store, case_id, run_id)
            status = rank_stored_run(engine, store, case_id, run_id)
            if status == PreliminaryStatus.AWAITING_FORWARD_TEST:
                forward_stored_run(engine, store, case_id, run_id)
    except PreflightFailed as failed:
        return {"state": "BLOCKED", "reasons": [str(failed)[:200]]}
    seconds = time.monotonic() - started
    with Session(engine) as session:
        run = session.get(Run, run_id)
        rows = session.scalars(select(Candidate).where(Candidate.run_id == run_id)).all()
        candidates = [{
            "vessel_id": c.vessel_id, "selection": (c.evidence or {}).get("selection"),
            "peak_time": c.peak_time and c.peak_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            **{k: getattr(c, k) for k in ("preliminary_score", "final_score", "peak_fit",
                                          "support_fit", "forward_median_iou")}}
            for c in rows if c.vessel_id]
        decision = run.decision_state
        supported = (run.summary or {}).get("forward", {}).get("supported", [])

    def read(name):
        return store.read(run_artifact_key(case_id, run_id, name))

    times, density = read_origin_slices(read("origin_slices.nc"))
    grid = density.grid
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
    evidence = json.loads(read("ais_evidence.json"))["vessels"]
    return {
        "state": "SUCCEEDED", "decision": {"state": decision}, "supported": supported,
        "candidates": candidates, "seconds": round(seconds, 3), "run_id": str(run_id),
        "rankings": atlas(candidates, config) | {"B4_peak_only": peak_only(evidence)},
        "peaks": peaks, "contours": json.load(io.BytesIO(read("contours.geojson")))["features"],
        "times": [t.isoformat() for t in times],
    }


def case_baselines(client, store, ids, run_id, folder) -> dict:
    with Session(client.app.state.engine) as session:
        run = session.get(Run, uuid.UUID(run_id))
        config = ScientificConfig.model_validate(run.config)
        slick_row = session.get(Slick, run.slick_id)
        slick, observed_at = to_shape(slick_row.geometry), slick_row.observed_at
        reports = tracks(session, run.case_id)
    times, density = read_origin_slices(store.read(run_artifact_key(
        uuid.UUID(ids["case"]), uuid.UUID(run_id), "origin_slices.nc")))
    grid = density.grid
    to_grid = Transformer.from_crs("EPSG:4326", grid.crs_proj4, always_xy=True)
    to_xy = lambda lon, lat: to_grid.transform(lon, lat)  # noqa: E731
    field = NetcdfForcingProvider((folder / "forcing.nc").read_bytes()).field
    b1, b2 = spatial(reports, slick, observed_at, times, to_xy, config)
    return {"B1_nearest_at_observation": b1, "B2_historical_proximity": b2,
            "B3_deterministic": deterministic(field, reports, slick, observed_at, to_xy,
                                              config, 1)}


def _region90(result):
    wide = [f for f in result.get("contours", []) if f["properties"]["level"] == 0.9]
    return shape(min(wide, key=lambda f: f["properties"]["time"])["geometry"]) if wide else None


def stability(results: list[dict]) -> dict:
    ran = [r for r in results if r["state"] == "SUCCEEDED"]
    if len(ran) < len(results) or not ran:
        return {"blocked": True}
    leaders = []
    for r in ran:
        ranking = r["rankings"]["ATLAS"]
        leaders.append(max(ranking, key=lambda v: (ranking[v], v)) if ranking else None)
    ious = []
    for a, b in combinations([_region90(r) for r in ran], 2):
        if a is not None and b is not None and a.union(b).area > 0:
            ious.append(a.intersection(b).area / a.union(b).area)
    return {"decision_agree": len({r["decision"]["state"] for r in ran}) == 1,
            "leader_agree": len(set(leaders)) == 1,
            "supported_agree": len({tuple(sorted(r["supported"])) for r in ran}) == 1,
            "region90_min_iou": min(ious) if ious else None,
            "seconds": [r["seconds"] for r in ran]}


def combine(results: list[dict], rule: str) -> dict:
    """A multi-seed decision. Uses only inference outputs."""
    first = dict(results[0])
    if rule == "single_seed1" or first["state"] != "SUCCEEDED":
        return first
    if any(r["state"] != "SUCCEEDED" for r in results):
        return {"state": "HARNESS_ERROR", "error": "seeds disagree on blocking"}
    states = [r["decision"]["state"] for r in results]
    common = set.intersection(*(set(r["supported"]) for r in results))
    threshold = {"consensus": None, "consensus_f20": 0.2, "consensus_f30": 0.3}[rule]
    if threshold is not None:
        def forward_ok(vessel):
            return all(next((c["forward_median_iou"] or 0.0 for c in r["candidates"]
                             if c["vessel_id"] == vessel), 0.0) >= threshold for r in results)
        common = {v for v in common if forward_ok(v)}
    if all(s == "SUPPORTED_LEADS" for s in states) and common:
        state = "SUPPORTED_LEADS"
    elif sum(s == "UNKNOWN_SOURCE" for s in states) * 2 > len(states) or (
            threshold is not None and all(s == "SUPPORTED_LEADS" for s in states)):
        state = "UNKNOWN_SOURCE"
    else:
        state = "AMBIGUOUS"
    ranking: dict = {}
    for r in results:
        for vessel, (tested, value) in r["rankings"]["ATLAS"].items():
            ranking.setdefault(vessel, [0.0, 0.0])
            ranking[vessel][0] += tested / len(results)
            ranking[vessel][1] += value / len(results)
    first["rankings"] = dict(first["rankings"]) | {"ATLAS": ranking}
    first["decision"] = {"state": state}
    first["supported"] = sorted(common) if state == "SUPPORTED_LEADS" else []
    first["seconds"] = sum(r["seconds"] for r in results)
    return first


def main(split: str, names: list[str]) -> None:
    if split not in ("x1dev", "x1heldout"):
        raise SystemExit("usage: attribution_x1.py x1dev|x1heldout [variant ...]")
    if split == "x1heldout":
        selection = json.loads(SELECTION.read_text())
        names = selection["variants"]
        if (OUT / split).exists():
            raise SystemExit("x1 held-out inference runs once")
    root = REPO_ROOT / "artifacts" / "evaluation" / f"x1-{split}-{uuid.uuid4().hex[:8]}"
    per: dict = {n: {s: [] for s in SEEDS} for n in names}
    stab: dict = {n: {} for n in names}
    with throwaway_database(f"atlas_eval_x1_{split.removeprefix('x1')}") as base:
        settings = base.model_copy(update={"artifact_root": root})
        store = LocalArtifactStore(root)
        with TestClient(create_app(settings)) as client:
            engine = client.app.state.engine
            for folder in cases(split):
                ids = create_and_load(client, folder)
                baselines = None
                for name in names:
                    config, sampling = VARIANTS[name]
                    results = []
                    for seed in SEEDS:
                        try:
                            result = run_one(engine, store, ids, config, seed, sampling)
                        except Exception as error:  # recorded, never dropped
                            result = {"state": "HARNESS_ERROR", "error": repr(error)[:400]}
                        if result["state"] == "SUCCEEDED" and baselines is None:
                            baselines = case_baselines(client, store, ids, result["run_id"],
                                                       folder)
                        if result["state"] == "SUCCEEDED":
                            result["rankings"] |= baselines
                        results.append(result | {"case": folder.name})
                        per[name][seed].append(results[-1])
                    stab[name][folder.name] = stability(results)
                    print(folder.name, name, [r.get("decision", {}).get("state", r["state"])
                                              for r in results],
                          [r.get("seconds") for r in results], flush=True)
    target = OUT / split
    for name in names:
        for rule in RULES:
            combined = [combine([per[name][s][i] for s in SEEDS], rule)
                        for i in range(len(per[name][SEEDS[0]]))]
            write_json(target / f"{name}__{rule}.json", {"split": split, "cases": combined})
        for seed in SEEDS:
            write_json(target / f"{name}__seed{seed}.json",
                       {"split": split, "cases": per[name][seed]})
    write_json(target / "stability.json", stab)
    print("written", target)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "", sys.argv[2:] or list(VARIANTS))
