"""Tabulate the x1 study (D120-D122) from scored metrics and seed stability.

  python3 scripts/evaluation/x1_report.py x1dev|x1heldout
Reads docs/evaluation/attribution_x1/metrics_<split>.json and artifacts/evaluation/x1/<split>/
stability.json; prints markdown tables. No truth is read here beyond the scored metrics.
"""

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def rate(entry: dict) -> str:
    return f"{entry['count']}/{entry['of']}"


def main(split: str) -> None:
    metrics = json.loads((ROOT / f"docs/evaluation/attribution_x1/metrics_{split}.json")
                         .read_text())["variants"]
    stability = json.loads((ROOT / f"artifacts/evaluation/x1/{split}/stability.json").read_text())
    print(f"### Ranking and decisions ({split})\n")
    print("| Variant | Rule | R@1 | R@3 | MRR | False lead | Correct lead | Abstain | "
          "Expected state | Unknown-source cases: false lead | Runtime median s |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for name in sorted(metrics):
        variant, rule = name.split("__")
        m = metrics[name]["overall"]
        atlas = m["ranking"].get("ATLAS", {})
        unknown = [f for f in metrics[name]["by_family"] if f[:3] in ("F03", "F07")]
        false_unknown = sum(metrics[name]["by_family"][f]["false_supported_lead"]["count"]
                            for f in unknown)
        cases_unknown = sum(metrics[name]["by_family"][f]["cases"] for f in unknown)
        mrr = atlas.get("mrr", {}).get("value")
        cells = [variant, rule,
                 rate(atlas["recall_at_1"]) if atlas else "-",
                 rate(atlas["recall_at_3"]) if atlas else "-",
                 f"{mrr:.2f}" if mrr is not None else "-",
                 rate(m["false_supported_lead"]), rate(m["correct_supported_lead"]),
                 rate(m["abstention_rate"]), rate(m["expected_state_met"]),
                 f"{false_unknown}/{cases_unknown}",
                 f"{m['runtime_s'].get('median', 0):.1f}"]
        print("| " + " | ".join(cells) + " |")
    print(f"\n### Seed stability across seeds 1-3 ({split})\n")
    print("| Variant | Decision agrees | Leader agrees | Supported set agrees | "
          "Min 90% region IoU (median over cases) | Seconds per run (median) |")
    print("|---|---|---|---|---|---|")
    for variant, cases in sorted(stability.items()):
        ran = [c for c in cases.values() if not c.get("blocked")]
        if not ran:
            continue
        ious = [c["region90_min_iou"] for c in ran if c["region90_min_iou"] is not None]
        seconds = [s for c in ran for s in c["seconds"]]
        print(f"| {variant} | {sum(c['decision_agree'] for c in ran)}/{len(ran)} | "
              f"{sum(c['leader_agree'] for c in ran)}/{len(ran)} | "
              f"{sum(c['supported_agree'] for c in ran)}/{len(ran)} | "
              f"{statistics.median(ious):.2f} | {statistics.median(seconds):.1f} |")


if __name__ == "__main__":
    main(sys.argv[1])
