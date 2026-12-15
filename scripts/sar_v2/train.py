"""Train an experimental atlas-sar/v2 model on the frozen Garcia-INPE split (D124).

  uv run python ../scripts/sar_v2/train.py ARCH DATA_ROOT OUT_DIR [--epochs 20] [--seed 0]

ARCH: tinyunet | unet_effb0. DATA_ROOT holds derived_nodata/ (float32 VV sigma0 dB, NaN no-data; garcia_nodata.py) and
IMAGES/LABELS-1D (0 sea, >0 slick). Uses only the train and val tiles of
docs/evaluation/sar_v2/splits.json; never reads test tiles. Writes OUT_DIR/ARCH.pt (weights,
outside Git) and docs/evaluation/sar_v2/train_ARCH.json.
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np
import rasterio
import torch
from PIL import Image

from atlas_science import sar_v2

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs/evaluation/sar_v2"
CROP = 256
GRID = tuple(round(t, 2) for t in np.arange(0.2, 0.91, 0.05))
LR = {"tinyunet": 1e-3, "unet_effb0": 3e-4}


def load_tile(root: Path, tile: str):
    """A Garcia tile (native about 20 m): (VV dB, contrast, valid, oil)."""
    with rasterio.open(root / "derived_nodata" / f"{tile}.tif") as data:  # 0.0 fill -> NaN
        db = data.read(1).astype(np.float32)
    truth = np.asarray(Image.open(root / "IMAGES/LABELS-1D" / f"{tile}_1D.png")) > 0
    valid = np.isfinite(db) & (db > -100)
    db = np.where(valid, db, 0.0).astype(np.float32)
    return db, sar_v2.local_contrast(db, valid), valid, truth


def edge_cut(rng, h, w):
    """A synthetic straight scene edge (S1 swath edges are slanted lines): True = no-data."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    angle = rng.uniform(0, 2 * np.pi)
    proj = np.cos(angle) * (xx - w / 2) + np.sin(angle) * (yy - h / 2)
    return proj > np.quantile(proj, 1 - rng.uniform(0.05, 0.45))


def load_gulf(name: str):
    """A GulfOilSAR window on the 20 m grid: (VV dB, contrast, valid, oil, labelled)."""
    d = ROOT / "data/raw/gulfoilsar/windows" / name
    with rasterio.open(d / "sigma0_vv_vh_db.tif") as data:
        vv = data.read(1).astype(np.float32)
        pixel = float(abs(data.transform.a))
    with rasterio.open(d / "labels.tif") as data:
        cls = data.read(1)
    valid = np.isfinite(vv)
    db, ok, f = sar_v2.to_model_grid(np.where(valid, vv, 0.0), valid, pixel)
    h, w = db.shape
    cls = np.pad(cls, ((0, h * f - cls.shape[0]), (0, w * f - cls.shape[1])), constant_values=255)
    blocks = cls.reshape(h, f, w, f)
    oil = (blocks == 1).mean((1, 3)) >= 0.5
    neg = (blocks == 0).mean((1, 3)) >= 0.5
    return db, sar_v2.local_contrast(db, ok), ok, oil, (oil | neg) & ok


def _augment(rng, arrays, flip=True):
    k = rng.integers(4)
    arrays = [np.rot90(a, k) for a in arrays]
    if flip and rng.random() < 0.5:
        arrays = [a[:, ::-1] for a in arrays]
    return arrays


def _input(rng, d, c, v, stats):
    """Gain offset (wind, incidence, calibration) on absolute dB only: contrast is unchanged."""
    return sar_v2.normalize(d + rng.uniform(-4.0, 4.0), c, v, *stats)


def sample(rng, tiles, stats, gulf=()):
    if gulf and rng.random() < 0.25:  # hard negatives: crops around labelled look-alikes
        db, con, valid, truth, labelled = gulf[rng.integers(len(gulf))]
        h, w = db.shape
        ys, xs = np.nonzero(labelled)
        k = rng.integers(len(ys))
        r = int(np.clip(ys[k] - CROP // 2, 0, h - CROP))
        c = int(np.clip(xs[k] - CROP // 2, 0, w - CROP))
        d, cc, v, t, lab = _augment(rng, [a[r:r + CROP, c:c + CROP]
                                          for a in (db, con, valid, truth, labelled)])
        return _input(rng, d, cc, v, stats), t.astype(np.float32), (v & lab).astype(np.float32)
    db, con, valid, truth = tiles[rng.integers(len(tiles))]
    h, w = db.shape
    if truth.any() and rng.random() < 0.5:
        ys, xs = np.nonzero(truth)
        k = rng.integers(len(ys))
        r = int(np.clip(ys[k] - CROP // 2 + rng.integers(-64, 65), 0, h - CROP))
        c = int(np.clip(xs[k] - CROP // 2 + rng.integers(-64, 65), 0, w - CROP))
    else:
        r, c = rng.integers(0, h - CROP + 1), rng.integers(0, w - CROP + 1)
    if rng.random() < 0.3:  # synthetic scene edge; contrast recomputed without the cut pixels
        cut = np.zeros_like(valid)
        cut[r:r + CROP, c:c + CROP] = edge_cut(rng, CROP, CROP)
        valid = valid & ~cut
        con = sar_v2.local_contrast(db, valid)
    d, cc, v, t = _augment(rng, [a[r:r + CROP, c:c + CROP] for a in (db, con, valid, truth)])
    return _input(rng, d, cc, v, stats), t.astype(np.float32), v.astype(np.float32)


def loss_fn(logits, target, weight, pos_weight):
    bce = torch.nn.functional.binary_cross_entropy_with_logits(
        logits, target, reduction="none", pos_weight=pos_weight)
    bce = (bce * weight).sum() / weight.sum().clamp(min=1)
    p = torch.sigmoid(logits) * weight
    inter = (p * target).sum()
    dice = 1 - (2 * inter + 1) / (p.sum() + (target * weight).sum() + 1)
    return bce + dice


def evaluate(network, tiles, stats, device, thresholds=(0.5,)):
    counts = {t: np.zeros(3, dtype=np.int64) for t in thresholds}  # tp, fp, fn
    for db, con, valid, truth in tiles:
        p, _ = sar_v2.probability(network, sar_v2.normalize(db, con, valid, *stats), device)
        for t in thresholds:
            pred = (p >= t) & valid
            counts[t] += [(pred & truth).sum(), (pred & ~truth & valid).sum(),
                          (~pred & truth & valid).sum()]
    return {t: float(c[0] / max(1, c.sum())) for t, c in counts.items()}, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("arch", choices=["tinyunet", "unet_effb0"])
    ap.add_argument("data", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--patience", type=int, default=5)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--steps", type=int, default=60)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--gulf", action="store_true", help="add GulfOilSAR train look-alike windows")
    args = ap.parse_args()
    tag = args.arch + ("_gulf" if args.gulf else "")

    split = json.loads((DOCS / "splits.json").read_text())["garcia"]
    train = [load_tile(args.data, t) for t in split["train"]["tiles"]]
    val = [load_tile(args.data, t) for t in split["val"]["tiles"]]
    pix = np.concatenate([np.clip(d[v], *sar_v2.CLIP_DB) for d, _, v, _ in train])
    con = np.concatenate([np.clip(c[v], -sar_v2.CONTRAST_CLIP_DB, sar_v2.CONTRAST_CLIP_DB)
                          for _, c, v, _ in train])
    stats = (float(pix.mean()), float(pix.std()), float(con.std()))
    del pix, con
    gulf = ([load_gulf(n) for n in json.loads((DOCS / "splits.json").read_text())["gulf"]["train"]
             ["windows"] if (ROOT / "data/raw/gulfoilsar/windows" / n / "labels.tif").exists()]
            if args.gulf else [])
    probe = np.random.default_rng(args.seed + 1)  # class balance of the crops actually sampled
    drawn = [sample(probe, train, stats, gulf) for _ in range(400)]
    oil = sum(float((t * w).sum()) for _, t, w in drawn) / sum(float(w.sum()) for _, _, w in drawn)
    pos_weight = float(min(10.0, (1 - oil) / oil))
    del drawn

    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    network = sar_v2.build(args.arch, pretrained_encoder=True).to(device)
    opt = torch.optim.AdamW(network.parameters(), lr=LR[args.arch], weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)
    pw = torch.tensor(pos_weight, device=device)
    history, best, best_state, waited = [], -1.0, None, 0
    started = time.perf_counter()
    for epoch in range(1, args.epochs + 1):
        network.train()
        losses = []
        for _ in range(args.steps):
            batch = [sample(rng, train, stats, gulf) for _ in range(args.batch)]
            x = torch.from_numpy(np.stack([b[0] for b in batch])).to(device)
            t = torch.from_numpy(np.stack([b[1] for b in batch]))[:, None].to(device)
            w = torch.from_numpy(np.stack([b[2] for b in batch]))[:, None].to(device)
            loss = loss_fn(network(x), t, w, pw)
            opt.zero_grad()
            loss.backward()
            opt.step()
            losses.append(float(loss))
        sched.step()
        network.eval()
        ious = evaluate(network, val, stats, device, GRID)[0]
        iou = max(ious.values())
        history.append({"epoch": epoch, "loss": round(float(np.mean(losses)), 4),
                        "val_best_iou": round(iou, 4),
                        "at_threshold": max(GRID, key=lambda t: ious[t]),
                        "elapsed_s": round(time.perf_counter() - started, 1)})
        print(history[-1], flush=True)
        if iou > best:
            best, waited = iou, 0
            best_state = {k: v.detach().cpu().clone() for k, v in network.state_dict().items()}
        else:
            waited += 1
            if waited >= args.patience:
                break

    # Threshold choice on validation, on the CPU (the deployment device).
    cpu = sar_v2.build(args.arch)
    cpu.load_state_dict(best_state)
    cpu.eval()
    grid = GRID
    ious, counts = evaluate(cpu, val, stats, "cpu", grid)
    threshold = max(grid, key=lambda t: (ious[t], -abs(t - 0.5)))
    meta = {
        "method_family": "atlas-sar/v2", "arch": args.arch, "variant": tag, "in_channels": sar_v2.CHANNELS,
        "mean_db": stats[0], "std_db": stats[1], "contrast_std_db": stats[2],
        "contrast_window_m": sar_v2.CONTRAST_WINDOW_M, "clip_db": list(sar_v2.CLIP_DB),
        "pixel_m": sar_v2.PIXEL_M, "threshold": float(threshold),
        "training": {"data": split["source"] if "source" in split else
                     "Garcia-INPE/oilspill-detection-dataset@1b9a62c",
                     "tiles": {"train": len(train), "val": len(val)}, "seed": args.seed,
                     "epochs_run": len(history), "best_val_iou": round(best, 4),
                     "gulf_windows": len(gulf), "sampled_oil_fraction": round(oil, 4),
                     "pos_weight": round(pos_weight, 3), "optimizer": f"AdamW lr {LR[args.arch]}",
                     "batch": args.batch, "steps_per_epoch": args.steps, "crop": CROP,
                     "augmentation": "rot90, flip (Garcia), gain +-4 dB on absolute dB, synthetic straight no-data edge p=0.3",
                     "device": device,
                     "encoder_weights": ("timm/efficientnet_b0.ra_in1k@1b5383e (Apache-2.0)"
                                         if args.arch == "unet_effb0" else "none")},
    }
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{tag}.pt"
    torch.save({"meta": meta, "state_dict": best_state}, path)
    digest = sar_v2.sha256_file(path)
    record = {"arch": args.arch, "variant": tag, "checkpoint_sha256": digest, "meta": meta, "history": history,
              "val_threshold_sweep": {str(t): round(ious[t], 4) for t in grid},
              "val_counts_at_threshold": dict(zip(("tp", "fp", "fn"),
                                                  map(int, counts[threshold]), strict=True)),
              "train_seconds": round(time.perf_counter() - started, 1)}
    (DOCS / f"train_{tag}.json").write_text(json.dumps(record, indent=1) + "\n")
    print(json.dumps({k: record[k] for k in ("checkpoint_sha256", "val_threshold_sweep")}))


if __name__ == "__main__":
    main()
