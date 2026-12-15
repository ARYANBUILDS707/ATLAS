"""Re-choose a v2 checkpoint's oil threshold on Garcia validation over a wider grid (D124).

The in-training grid stopped at 0.9 and every run peaked at that edge. This sweeps 0.50-0.99 on
the CPU (the deployment device), validation tiles only, writes the threshold into the checkpoint
and re-pins its SHA-256 in docs/evaluation/sar_v2/train_VARIANT.json.

  uv run python ../scripts/sar_v2/threshold.py VARIANT [VARIANT ...]
"""

import json
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).parent))
from train import DOCS, ROOT, evaluate, load_tile  # noqa: E402

from atlas_science import sar_v2  # noqa: E402

GRID = tuple(round(float(t), 2) for t in np.arange(0.50, 0.96, 0.05)) + (0.97, 0.98, 0.99)

split = json.loads((DOCS / "splits.json").read_text())["garcia"]
val = [load_tile(ROOT / "data/raw/garcia", t) for t in split["val"]["tiles"]]
for variant in sys.argv[1:]:
    path = ROOT / "models/sar_v2" / f"{variant}.pt"
    blob = torch.load(path, map_location="cpu", weights_only=True)
    meta = blob["meta"]
    network = sar_v2.build(meta["arch"])
    network.load_state_dict(blob["state_dict"])
    network.eval()
    stats = (meta["mean_db"], meta["std_db"], meta["contrast_std_db"])
    ious, counts = evaluate(network, val, stats, "cpu", GRID)
    threshold = max(GRID, key=lambda t: (ious[t], -abs(t - 0.5)))
    meta["threshold"] = float(threshold)
    meta["threshold_rule"] = "max Garcia-val IoU over 0.50-0.99, CPU"
    torch.save({"meta": meta, "state_dict": blob["state_dict"]}, path)
    record_path = DOCS / f"train_{variant}.json"
    record = json.loads(record_path.read_text())
    record["meta"] = meta
    record["checkpoint_sha256"] = sar_v2.sha256_file(path)
    record["val_threshold_sweep_wide"] = {str(t): round(ious[t], 4) for t in GRID}
    record["val_counts_at_threshold"] = dict(zip(("tp", "fp", "fn"),
                                                 map(int, counts[threshold]), strict=True))
    record_path.write_text(json.dumps(record, indent=1) + "\n")
    print(variant, threshold, round(ious[threshold], 4), record["checkpoint_sha256"][:12])
