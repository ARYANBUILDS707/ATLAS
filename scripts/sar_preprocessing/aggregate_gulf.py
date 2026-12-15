"""Sum the GulfOilSAR validation detector runs per detector and variant (D125).

  python3 ../scripts/sar_preprocessing/aggregate_gulf.py RUN_DIR OUT_JSON
"""

import json
import sys
from pathlib import Path

runs = [json.loads(p.read_text()) for p in sorted(Path(sys.argv[1]).glob("*.json"))]
total = {}
for r in runs:
    for key, row in r["runs"].items():
        t = total.setdefault(key, {"windows": 0, "lookalike_px": 0, "lookalike_marked_oil_px": 0,
                                   "flagged_km2": 0.0, "flagged_on_vv_noise_floor_km2": 0.0,
                                   "flagged_on_vv_low_snr_km2": 0.0, "candidates": 0})
        t["windows"] += 1
        for k in ("lookalike_px", "lookalike_marked_oil_px", "candidates"):
            t[k] += row[k]
        for k in ("flagged_km2", "flagged_on_vv_noise_floor_km2", "flagged_on_vv_low_snr_km2"):
            t[k] += row[k]
for t in total.values():
    t["lookalike_fp_fraction"] = round(t["lookalike_marked_oil_px"] / max(1, t["lookalike_px"]), 4)
    t["share_of_flags_on_noise_limited_vv"] = round(
        (t["flagged_on_vv_noise_floor_km2"] + t["flagged_on_vv_low_snr_km2"]) / max(1e-9, t["flagged_km2"]), 3)
    for k in ("flagged_km2", "flagged_on_vv_noise_floor_km2", "flagged_on_vv_low_snr_km2"):
        t[k] = round(t[k], 3)
inputs = {k: round(sum(r["inputs"][k]["vv_internal_no_data"] for r in runs) / len(runs), 5)
          for k in "ABC"}
out = {"windows": len(runs), "split": "GulfOilSAR validation (development data, previously inspected)",
       "mean_vv_internal_no_data": inputs, "by_detector_variant": total}
Path(sys.argv[2]).write_text(json.dumps(out, indent=1) + "\n")
print(json.dumps(inputs))
for k, t in sorted(total.items()):
    print(f"{k:22s} LA-FP {t['lookalike_fp_fraction']:.4f} flagged {t['flagged_km2']:8.2f} km2 noise-limited share {t['share_of_flags_on_noise_limited_vv']}")
