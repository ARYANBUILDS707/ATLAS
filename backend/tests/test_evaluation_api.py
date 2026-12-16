"""Recorded evaluation results are served unchanged and labelled with their protocol. No database."""

import json

from conftest import make_settings
from fastapi.testclient import TestClient

from atlas_api.api.v1 import evaluation
from atlas_api.main import create_app


def summary(closed_port) -> dict:
    response = TestClient(create_app(make_settings(postgres_port=closed_port))).get(
        "/api/v1/evaluation/summary")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_detection_metrics_match_the_recorded_files(closed_port):
    body = summary(closed_port)
    assert body["detection_status"] == "PARTIAL"
    recorded = json.loads((evaluation.EVALUATION / "sar_physics" / "garcia_test.json").read_text())
    garcia = next(s for s in body["detection"] if s["dataset"] == "Garcia-INPE test")
    physics = next(r for r in garcia["rows"] if r["detector"].startswith("Physics-aware, all"))
    assert physics["iou"] == recorded["metrics"]["physics|all"]["iou"]
    assert garcia["samples"] == recorded["samples"]
    assert all(s["protocol"] and s["source"] for s in body["detection"])
    spill = next(s for s in body["detection"] if s["dataset"].startswith("NGA-Spill sample"))
    assert {r["detector"] for r in spill["rows"]} == {
        "Classical dark-region (default)", "TideTrace U-Net++ (experimental)"}


def test_attribution_results_keep_the_false_leads(closed_port):
    body = summary(closed_port)
    recorded = json.loads((evaluation.EVALUATION / "metrics_heldout.json").read_text())["overall"]
    heldout = body["attribution"][0]
    assert heldout["false_supported_lead"] == recorded["false_supported_lead"]
    assert heldout["correct_supported_lead"] == recorded["correct_supported_lead"]
    assert heldout["decisions"] == recorded["decisions"]
    assert body["sensitivity"]["split"] == "dev"


def test_a_missing_file_is_unavailable_not_invented(closed_port, monkeypatch, tmp_path):
    monkeypatch.setattr(evaluation, "EVALUATION", tmp_path)
    body = summary(closed_port)
    assert body["detection"] == [] and body["attribution"] == []
    assert body["sensitivity"] is None and body["engineering_tests"] is None
    assert body["capabilities"] is None


def test_capability_metadata_points_at_real_files_and_passing_suites(closed_port):
    from atlas_api.config import REPO_ROOT

    body = summary(closed_port)
    meta = body["capabilities"]
    assert meta["version"] and meta["recorded_at"] and len(meta["capabilities"]) == 7
    recorded = {s["name"]: s for s in body["engineering_tests"]["suites"]}
    for capability in meta["capabilities"]:
        assert capability["built"] and capability["tests"] and capability["suites"]
        for path in capability["built"] + capability["tests"]:
            assert (REPO_ROOT / path).is_file(), path
        for suite in capability["suites"]:
            assert suite in recorded, suite
        assert capability["validation"]["label"] and capability["validation"]["reason"]


def test_a_set_without_labelled_oil_is_flagged_not_scored(closed_port):
    body = summary(closed_port)
    counts = {}
    for key in ("garcia_test", "nga_heldout", "gulf_test"):
        recorded = json.loads((evaluation.EVALUATION / "sar_physics" / f"{key}.json").read_text())
        tp, _fp, fn = recorded["pixel_counts_tp_fp_fn"]["classical_vv"]
        counts[key] = tp + fn
    by_name = {s["dataset"]: s for s in body["detection"]}
    assert by_name["GulfOilSAR test"]["labelled_oil_pixels"] == counts["gulf_test"] == 0
    assert by_name["Garcia-INPE test"]["labelled_oil_pixels"] == counts["garcia_test"] > 0
    assert by_name["NGA-Spill held-out"]["labelled_oil_pixels"] == counts["nga_heldout"] > 0


def test_every_served_number_matches_its_record(closed_port):
    body = summary(closed_port)
    sets = {"Garcia-INPE test": "garcia_test", "NGA-Spill held-out": "nga_heldout", "GulfOilSAR test": "gulf_test"}
    keys = {"Classical dark-region (default)": "classical_vv", "Multi-scale (experimental)": "classical_x1_vv",
            "Physics-aware, all candidates (experimental)": "physics|all",
            "Physics-aware, without unsupported (experimental)": "physics|not_unsupported"}
    for entry in body["detection"]:
        if entry["dataset"] not in sets:
            continue
        raw = json.loads((evaluation.EVALUATION / "sar_physics" / f"{sets[entry['dataset']]}.json").read_text())
        assert entry["samples"] == raw["samples"]
        for row in entry["rows"]:
            key = keys[row["detector"]]
            for metric in ("iou", "precision", "recall", "dice"):
                assert row[metric] == raw["metrics"][key][metric]
            assert row["lookalike_false_positive_fraction"] == raw["lookalike_fp_fraction"][key]
    spill = json.loads((evaluation.EVALUATION / "sar_nga_spill.json").read_text())
    served = next(s for s in body["detection"] if s["dataset"].startswith("NGA-Spill sample"))
    classical = next(r for r in served["rows"] if r["detector"].startswith("Classical"))
    assert classical["iou"] == spill["metrics"]["classical"]["iou"]

    held = json.loads((evaluation.EVALUATION / "metrics_heldout.json").read_text())["overall"]
    x1 = json.loads((evaluation.EVALUATION / "attribution_x1" / "metrics_x1heldout.json").read_text())
    x1 = x1["variants"]["v3_original__seed1"]["overall"]
    for served_set, raw in zip(body["attribution"], (held, x1), strict=True):
        assert served_set["ranking"]["ATLAS"] == raw["ranking"]["ATLAS"]
        assert served_set["false_supported_lead"] == raw["false_supported_lead"]
        assert served_set["cases"] == raw["cases"]
    seeds = json.loads((evaluation.EVALUATION / "sensitivity.json").read_text())["totals"]
    for name, totals in body["sensitivity"]["totals"].items():
        assert totals["decision_changed"] == seeds[name]["decision_changed"]
        assert totals["cases"] == seeds[name]["cases"]
