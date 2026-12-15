"""Score the x1 study's predictions (D120-D122). Evaluator-only; reuses the frozen scorer's rules.

    uv run python -m atlas_evaluation.score_x1 x1dev|x1heldout

Reads artifacts/evaluation/x1/<split>/<variant>__<rule>.json (written by inference with no access
to truth) and writes docs/evaluation/attribution_x1/metrics_<split>.json.
"""

import hashlib
import json
import sys

from atlas_evaluation.generate import REPO
from atlas_evaluation.score import aggregate, score_case

KEEP = ("recall_at_1", "recall_at_3", "mrr")


def summary(overall: dict) -> dict:
    ranking = overall["ranking"]
    return {
        "ranking": {m: {k: ranking[m][k] for k in KEEP} for m in sorted(ranking)},
        **{k: overall[k] for k in (
            "false_supported_lead", "correct_supported_lead", "abstention_rate", "unknown_rate",
            "ambiguous_rate", "expected_state_met", "decisions", "origin_error_km",
            "region_90_inclusion", "runtime_s", "failures", "runs", "cases")},
    }


def main(split: str) -> None:
    source = REPO / "artifacts" / "evaluation" / "x1" / split
    truth_root = REPO / "evaluation" / "truth" / split
    cases = sorted(p.name for p in truth_root.iterdir())
    result: dict = {"split": split, "variants": {}}
    for path in sorted(source.glob("*__*.json")):
        content = path.read_bytes()
        predictions = json.loads(content)["cases"]
        if sorted(p["case"] for p in predictions) != cases:
            raise SystemExit(f"{path.name} does not cover exactly the cases of {split}")
        rows = [score_case(p, json.loads((truth_root / p["case"] / "truth.json").read_text()))
                for p in predictions]
        families = sorted({r["family"] + (f"-{r['variant']}" if r["variant"] else "")
                           for r in rows})
        result["variants"][path.stem] = {
            "predictions_sha256": hashlib.sha256(content).hexdigest(),
            "overall": summary(aggregate(rows)),
            "by_family": {f: summary(aggregate([
                r for r in rows if r["family"] + (f"-{r['variant']}" if r["variant"] else "") == f
            ])) for f in families},
            "cases": [{k: r.get(k) for k in ("case", "family", "variant", "state", "expected",
                                              "source_present", "correct_lead", "false_leads")}
                      | {"rank_atlas": (r.get("ranks") or {}).get("ATLAS")} for r in rows],
        }
    target = REPO / "docs" / "evaluation" / "attribution_x1" / f"metrics_{split}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(target, len(result["variants"]), "prediction sets")


if __name__ == "__main__":
    main(sys.argv[1])
