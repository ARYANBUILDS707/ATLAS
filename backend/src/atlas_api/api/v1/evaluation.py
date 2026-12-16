"""Recorded scientific evaluation results, read-only (D131).

Serves numbers already published under `docs/evaluation/`, each with its dataset and protocol, so
research mode never copies metrics into frontend code. Nothing is computed or re-scored here, and
the evaluator-only ground truth is never read. A missing file is reported as unavailable, not filled in.
"""

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Response

from atlas_api.config import REPO_ROOT

router = APIRouter(prefix="/evaluation", tags=["evaluation"])

EVALUATION = REPO_ROOT / "docs" / "evaluation"

# The recorded detection status (docs/evaluation/sar_nga_spill.md, sar_physics/README.md). Attribution
# status comes from the methodology validation record served by /methodology, not from here.
DETECTION_STATUS = "PARTIAL"

# Detector keys in the recorded files and how they are named in the interface.
DETECTORS = {
    "classical_vv": "Classical dark-region (default)",
    "classical_x1_vv": "Multi-scale (experimental)",
    "physics|all": "Physics-aware, all candidates (experimental)",
    "physics|not_unsupported": "Physics-aware, without unsupported (experimental)",
}

PHYSICS_SETS = [
    ("garcia_test", "Garcia-INPE test", "CC BY 4.0"),
    ("nga_heldout", "NGA-Spill held-out", "CC BY 4.0"),
    ("gulf_test", "GulfOilSAR test", "CC BY 4.0"),
]

ATTRIBUTION_KEYS = (
    "cases", "decisions", "false_supported_lead", "correct_supported_lead", "abstention_rate",
    "expected_state_met", "source_present_eligible", "origin_error_km", "region_50_inclusion",
    "region_90_inclusion",
)


def _read(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _oil_pixels(data: dict) -> int | None:
    counts = data.get("pixel_counts_tp_fp_fn", {}).get("classical_vv")
    return None if not counts else counts[0] + counts[2]


def _detection() -> list[dict]:
    sets: list[dict] = []
    for key, name, licence in PHYSICS_SETS:
        data = _read(EVALUATION / "sar_physics" / f"{key}.json")
        if not data:
            continue
        rows = []
        for detector, label in DETECTORS.items():
            metrics = data.get("metrics", {}).get(detector)
            if metrics is None:
                continue
            rows.append({
                "detector": label,
                **{m: metrics.get(m) for m in ("iou", "precision", "recall", "dice")},
                "lookalike_false_positive_fraction": data.get("lookalike_fp_fraction", {}).get(detector),
            })
        sets.append({
            "dataset": name, "licence": licence, "samples": data.get("samples"),
            "protocol": "Retrospective: physics-aware detector chosen on development data; these "
                        "tiles were inspected before, so this is not a fresh validation.",
            "scored_support": data.get("scored_support"),
            "lookalike_pixels": data.get("lookalike_pixels"),
            # True oil plus missed oil pixels in the record; zero means IoU, precision and recall
            # have nothing to measure and only the look-alike fraction is meaningful.
            "labelled_oil_pixels": _oil_pixels(data),
            "rows": rows, "source": f"docs/evaluation/sar_physics/{key}.json",
        })
    spill = _read(EVALUATION / "sar_nga_spill.json")
    if spill:
        labels = {"classical": "Classical dark-region (default)",
                  "pretrained": "TideTrace U-Net++ (experimental)"}
        sets.append({
            "dataset": f"{spill['dataset']['name']} sample", "licence": spill["dataset"]["licence"],
            "samples": spill["dataset"]["scored"],
            "protocol": "Independent sample fixed before any result (60 tiles, all containing oil); "
                        "shipped settings, nothing tuned. Look-alike false alarms not measurable.",
            "scored_support": "all pixels of the sampled tiles",
            "lookalike_pixels": None,
            "labelled_oil_pixels": None,
            "rows": [{"detector": labels[k], **{m: v.get(m) for m in ("iou", "precision", "recall", "dice")},
                      "lookalike_false_positive_fraction": None}
                     for k, v in spill["metrics"].items() if k in labels],
            "source": "docs/evaluation/sar_nga_spill.json",
        })
    return sets


def _attribution() -> list[dict]:
    sets = []
    heldout = _read(EVALUATION / "metrics_heldout.json")
    if heldout:
        overall = heldout["overall"]
        sets.append({
            "name": "Held-out synthetic set (M5.1)",
            "protocol": "16 synthetic cases with known truth, frozen before inference, run once "
                        "through the real API and scored by a separate scorer.",
            **{k: overall.get(k) for k in ATTRIBUTION_KEYS},
            "ranking": overall.get("ranking", {}),
            "failures": [
                {"case": c["case"], "family": c["family"], "state": c["state"],
                 "expected": c.get("expected"), "source_present": c.get("source_present"),
                 "false_leads": c.get("false_leads", [])}
                for c in heldout.get("cases", []) if c.get("false_leads")],
            "source": "docs/evaluation/metrics_heldout.json",
        })
    x1 = _read(EVALUATION / "attribution_x1" / "metrics_x1heldout.json")
    original = (x1 or {}).get("variants", {}).get("v3_original__seed1")
    if original:
        overall = original.get("overall", {})
        sets.append({
            "name": "Fresh held-out synthetic set (x1 study, original V3 method)",
            "protocol": "29 newly generated synthetic cases, run once and scored once (D120-D122).",
            **{k: overall.get(k) for k in ATTRIBUTION_KEYS},
            "ranking": overall.get("ranking", {}),
            "failures": [
                {"case": c["case"], "family": c["family"], "state": c["state"],
                 "expected": c.get("expected"), "source_present": c.get("source_present"),
                 "false_leads": c.get("false_leads", [])}
                for c in original.get("cases", []) if c.get("false_leads")],
            "source": "docs/evaluation/attribution_x1/metrics_x1heldout.json",
        })
    return sets


@router.get("/summary")
def summary(response: Response) -> dict:
    """Recorded results with their datasets and protocols. Read-only; nothing is recomputed."""
    response.headers["Cache-Control"] = "no-store"
    sensitivity = _read(EVALUATION / "sensitivity.json")
    return {
        "detection_status": DETECTION_STATUS,
        "detection": _detection(),
        "attribution": _attribution(),
        "sensitivity": None if not sensitivity else {
            "split": sensitivity.get("split"), "note": sensitivity.get("note"),
            "totals": sensitivity.get("totals"), "source": "docs/evaluation/sensitivity.json",
        },
        "engineering_tests": _read(EVALUATION / "engineering_tests.json"),
        "capabilities": _read(EVALUATION / "capabilities.json"),
        "semantics": "Recorded results from docs/evaluation. Synthetic attribution results do not "
                     "establish real-world accuracy; detection results are partial.",
    }
