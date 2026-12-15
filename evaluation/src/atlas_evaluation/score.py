"""Score recorded predictions against truth. Evaluator-only; shares no solver code with inference.

    uv run python -m atlas_evaluation.score dev
    uv run python -m atlas_evaluation.score heldout

It reads `artifacts/evaluation/predictions_<split>.json`, which inference wrote without access to
truth, and writes `docs/evaluation/metrics_<split>.json`. Every rate is given with its counts.
"""

import hashlib
import json
import statistics
import sys
from datetime import datetime

import numpy as np
from pyproj import Geod
from shapely.geometry import Point, shape

from atlas_evaluation.generate import REPO

_GEOD = Geod(ellps="WGS84")


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def source_present(truth: dict) -> bool:
    """A vessel source that reports AIS and that V3 does not expect to remain unknown."""
    source = truth["source"]
    expected = truth["expected"]["states"] or []
    return (source["type"] == "vessel" and bool(source["reported_in_ais"])
            and "UNKNOWN_SOURCE" not in expected)


def rank_of(ranking: dict, vessel: str) -> int | None:
    """Pessimistic: every vessel tied with the source counts as ahead of it."""
    if vessel not in ranking:
        return None
    return sum(score >= ranking[vessel] for score in ranking.values())


def release_path(truth: dict) -> list[tuple[float, float]]:
    """Positions the source actually occupied while releasing."""
    release = truth["release"]
    points = [(release["lon"], release["lat"])]
    start, end = _time(release["start"]), _time(release["end"])
    track = truth.get("source_track") or []
    if release["moving"] and track:
        stamps = np.array([_time(row[0]).timestamp() for row in track])
        lon = np.array([row[1] for row in track])
        lat = np.array([row[2] for row in track])
        inside = np.linspace(start.timestamp(), end.timestamp(), 31)
        points = list(zip(np.interp(inside, stamps, lon), np.interp(inside, stamps, lat),
                          strict=True))
    return points


def _distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    return _GEOD.inv(a[0], a[1], b[0], b[1])[2]


def origin(prediction: dict, truth: dict) -> dict | None:
    """At the saved slice nearest the middle of the true release."""
    release = truth["release"]
    if not release or not prediction["peaks"]:
        return None
    start, end = _time(release["start"]), _time(release["end"])
    middle = start + (end - start) / 2
    peak = min(prediction["peaks"], key=lambda p: abs(_time(p["time"]) - middle))
    path = release_path(truth)
    centre = path[len(path) // 2]
    result = {
        "slice": peak["time"],
        "slice_offset_min": abs((_time(peak["time"]) - middle).total_seconds()) / 60,
        "error_km": min(_distance_m((peak["lon"], peak["lat"]), p) for p in path) / 1000,
    }
    for feature in prediction["contours"]:
        properties = feature["properties"]
        if properties["time"] == peak["time"]:
            label = f"{round(properties['level'] * 100)}"
            region = shape(feature["geometry"])
            result[f"inside_{label}"] = region.covers(Point(centre))
            result[f"any_inside_{label}"] = any(region.covers(Point(p)) for p in path)
            result[f"area_{label}_km2"] = properties["area_m2"] / 1e6
    return result


def time_error_minutes(prediction: dict, truth: dict, vessel: str | None) -> float | None:
    """How far the vessel's peak-fit time lies outside the true release interval."""
    release = truth["release"]
    row = next((c for c in prediction["candidates"] if c["vessel_id"] == vessel), None)
    if not release or row is None or not row["peak_time"]:
        return None
    moment = _time(row["peak_time"])
    early = (_time(release["start"]) - moment).total_seconds()
    late = (moment - _time(release["end"])).total_seconds()
    return max(0.0, early, late) / 60


def score_case(prediction: dict, truth: dict) -> dict:
    state = ((prediction.get("decision") or {}).get("state")
             if prediction["state"] == "SUCCEEDED" else prediction["state"])
    source = truth["source"]["vessel_id"]
    expected = truth["expected"]["states"]
    supported = prediction.get("supported", [])
    row = {
        "case": prediction["case"], "family": truth["family"], "variant": truth["variant"],
        "job": prediction["state"], "state": state, "expected": expected,
        "expected_met": None if not expected else state in expected,
        "source_present": source_present(truth), "source": source,
        "seconds": prediction.get("seconds"), "supported": supported,
        "correct_lead": bool(source) and truth["source"]["reported_in_ais"] and source in supported,
        "false_leads": [v for v in supported if v != source
                        or not truth["source"]["reported_in_ais"]],
    }
    if prediction["state"] == "SUCCEEDED":
        ranking = prediction["rankings"]
        row["ranks"] = {m: rank_of(r, source) for m, r in ranking.items()} if source else {}
        row["ranked_vessels"] = {m: len(r) for m, r in ranking.items()}
        row["origin"] = origin(prediction, truth)
        leader = max(ranking["ATLAS"], key=ranking["ATLAS"].get, default=None)
        row["time_error_source_min"] = time_error_minutes(prediction, truth, source)
        row["time_error_leader_min"] = time_error_minutes(prediction, truth, leader)
    return row


def _rate(hits: int, total: int) -> dict:
    return {"count": hits, "of": total, "rate": None if not total else hits / total}


def _spread(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {"n": len(values), "median": statistics.median(values),
            "mean": statistics.fmean(values), "max": max(values), "min": min(values)}


def aggregate(rows: list[dict]) -> dict:
    ran = [r for r in rows if r["job"] == "SUCCEEDED"]
    eligible = [r for r in ran if r["source_present"]]
    methods = sorted(ran[0]["ranks"] | ran[0]["ranked_vessels"]) if ran else []
    ranking = {}
    for method in methods:
        ranks = [r["ranks"].get(method) for r in eligible]
        ranking[method] = {
            "recall_at_1": _rate(sum(k == 1 for k in ranks), len(ranks)),
            "recall_at_3": _rate(sum(k is not None and k <= 3 for k in ranks), len(ranks)),
            "mrr": {"value": statistics.fmean([0 if k is None else 1 / k for k in ranks])
                    if ranks else None, "of": len(ranks)},
            "source_not_ranked": sum(k is None for k in ranks),
        }
    origins = [r["origin"] for r in ran if r["origin"]]
    states = [r["state"] for r in rows]
    return {
        "cases": len(rows), "runs": len(ran),
        "source_present_eligible": len(eligible),
        "ineligible_for_ranking": [
            {"case": r["case"], "family": r["family"], "job": r["job"]}
            for r in rows if r not in eligible],
        "ranking": ranking,
        "origin_error_km": _spread([o["error_km"] for o in origins]),
        "region_50_inclusion": _rate(sum(o.get("inside_50", False) for o in origins),
                                     len(origins)),
        "region_90_inclusion": _rate(sum(o.get("inside_90", False) for o in origins),
                                     len(origins)),
        "region_50_area_km2": _spread([o["area_50_km2"] for o in origins if "area_50_km2" in o]),
        "region_90_area_km2": _spread([o["area_90_km2"] for o in origins if "area_90_km2" in o]),
        "release_time_error_source_min": _spread(
            [r["time_error_source_min"] for r in eligible
             if r["time_error_source_min"] is not None]),
        "release_time_error_leader_min": _spread(
            [r["time_error_leader_min"] for r in eligible
             if r["time_error_leader_min"] is not None]),
        "decisions": {state: states.count(state) for state in sorted(set(map(str, states)))},
        "false_supported_lead": _rate(sum(bool(r["false_leads"]) for r in rows), len(rows)),
        "correct_supported_lead": _rate(sum(r["correct_lead"] for r in eligible), len(eligible)),
        "unknown_rate": _rate(states.count("UNKNOWN_SOURCE"), len(rows)),
        "ambiguous_rate": _rate(states.count("AMBIGUOUS"), len(rows)),
        "abstention_rate": _rate(sum(s != "SUPPORTED_LEADS" for s in states), len(rows)),
        "expected_state_met": _rate(sum(r["expected_met"] is True for r in rows),
                                    sum(r["expected_met"] is not None for r in rows)),
        "runtime_s": _spread([r["seconds"] for r in ran if r["seconds"] is not None]),
        "failures": _rate(sum(r["job"] not in ("SUCCEEDED", "BLOCKED") for r in rows), len(rows)),
    }


def main(split: str) -> None:
    source = REPO / "artifacts" / "evaluation" / f"predictions_{split}.json"
    content = source.read_bytes()
    predictions = json.loads(content)["cases"]
    truth_root = REPO / "evaluation" / "truth" / split
    if split == "heldout":
        frozen = json.loads((REPO / "docs" / "evaluation" / "freeze.json").read_text())
        for name, expected in frozen["scorer_sha256"].items():
            if hashlib.sha256((REPO / name).read_bytes()).hexdigest() != expected:
                raise SystemExit(f"{name} changed after the freeze")
    cases = sorted(p.name for p in truth_root.iterdir())
    if sorted(p["case"] for p in predictions) != cases:
        raise SystemExit("predictions do not cover exactly the cases of this split")
    rows = [score_case(p, json.loads((truth_root / p["case"] / "truth.json").read_text()))
            for p in predictions]
    families = sorted({r["family"] for r in rows})
    result = {
        "split": split, "predictions_sha256": hashlib.sha256(content).hexdigest(),
        "overall": aggregate(rows),
        "by_family": {f: aggregate([r for r in rows if r["family"] == f]) for f in families},
        "cases": rows,
    }
    target = REPO / "docs" / "evaluation" / f"metrics_{split}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(json.dumps(result["overall"], indent=1, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1])
