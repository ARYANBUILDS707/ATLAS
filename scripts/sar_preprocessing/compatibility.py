"""Training versus deployment imagery statistics (D125). Reads local files only.

  uv run python ../scripts/sar_preprocessing/compatibility.py OUT_JSON

VV statistics per source on its native grid and on the 20 m model grid: pixel size, units,
noise handling, percentiles, fractions below -35 and -40 dB, invalid and internal-hole fractions,
and an equivalent-number-of-looks estimate (mean^2/variance of linear power in 7x7 windows,
median over the most homogeneous quarter of windows).
"""

import json
import sys
from pathlib import Path

import numpy as np
import rasterio
from scipy import ndimage

from atlas_science import sar_v2

ROOT = Path(__file__).resolve().parents[2]
RAW, PROC = ROOT / "data/raw", ROOT / "data/processed/sar_preprocessing"


def holes(valid):
    labels, _ = ndimage.label(~valid)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    return float(((labels > 0) & ~np.isin(labels, edge)).mean())


def enl(db, valid):
    p = np.where(valid, 10 ** (db / 10), np.nan)
    h, w = (s // 7 * 7 for s in p.shape)
    blocks = p[:h, :w].reshape(h // 7, 7, w // 7, 7).transpose(0, 2, 1, 3).reshape(-1, 49)
    blocks = blocks[np.isfinite(blocks).all(1)]
    if len(blocks) < 20:
        return None
    m, v = blocks.mean(1), blocks.var(1)
    cv = np.sqrt(v) / m
    keep = cv <= np.quantile(cv, 0.25)
    return round(float(np.median(m[keep] ** 2 / v[keep])), 2)


def stats(arrays, pixel_m):
    db = np.concatenate([d[v] for d, v in arrays])
    tot = sum(v.size for _, v in arrays)
    grid = [sar_v2.to_model_grid(np.where(v, d, 0), v, pixel_m)[:2] for d, v in arrays]
    gdb = np.concatenate([d[v] for d, v in grid])
    return {"pixel_m": pixel_m, "samples": len(arrays),
            "valid_fraction": round(float(sum(v.sum() for _, v in arrays) / tot), 4),
            "internal_hole_fraction": round(float(np.mean([holes(v) for _, v in arrays])), 5),
            "vv_db_percentiles_1_5_50_95": [round(float(x), 2) for x in np.percentile(db, [1, 5, 50, 95])],
            "below_minus35_db": round(float((db < -35).mean()), 5),
            "below_minus40_db": round(float((db < -40).mean()), 5),
            "min_db": round(float(db.min()), 2),
            "model_grid_20m": {"vv_db_percentiles_1_5_50": [round(float(x), 2) for x in np.percentile(gdb, [1, 5, 50])],
                               "below_minus40_db": round(float((gdb < -40).mean()), 5),
                               "enl_median": float(np.nanmedian([e for e in (enl(d, v) for d, v in grid) if e]))},
            "enl_native_median": float(np.nanmedian([e for e in (enl(d, v) for d, v in arrays) if e]))}


def read_db(path, band=1, linear=False):
    with rasterio.open(path) as f:
        a = f.read(band).astype(np.float64)
        px = abs(f.transform.a) if f.crs.is_projected else abs(f.transform.a) * 111320 * np.cos(
            np.deg2rad(f.bounds.top))
    if linear:
        with np.errstate(divide="ignore", invalid="ignore"):
            a = np.where(a > 0, 10 * np.log10(a), np.nan)
    return a, np.isfinite(a), px


def main(out):
    split = json.loads((ROOT / "docs/evaluation/sar_v2/splits.json").read_text())["garcia"]
    res = {}
    garcia = [read_db(RAW / "garcia/derived_nodata" / f"{t}.tif") for t in split["train"]["tiles"]]
    res["garcia_train (SNAP NR_Orb_Cal_TC, clip floor, ~20 m)"] = stats(
        [(d, v) for d, v, _ in garcia], float(np.median([p for _, _, p in garcia])))
    nga = json.loads((ROOT / "docs/evaluation/sar_experimental/splits.json").read_text())["heldout"]
    ng = [read_db(RAW / "nga_spill" / i) for i, _ in nga]
    res["nga_heldout (processing not stated, 10 m)"] = stats([(d, v) for d, v, _ in ng], 10.0)
    for scene in ("mc20", "fl20240816"):
        for name, f, lin in (("A with-noise", "A_with-noise.tif", False),
                             ("B nr-nan (original)", "B_nr-nan.tif", False),
                             ("C nr-snap-clip", "C_nr-snap-clip_linear.tif", True)):
            d, v, px = read_db(PROC / scene / f, 1, lin)
            res[f"{scene} {name}"] = stats([(d, v)], px)
    gulf = sorted((PROC / "gulf_val").glob("*/C_nr-snap-clip_linear.tif"))
    if gulf:
        for name, f, lin in (("B nr-nan (original)", "B_nr-nan.tif", False),
                             ("C nr-snap-clip", "C_nr-snap-clip_linear.tif", True)):
            arr = [read_db(g.parent / f, 1, lin) for g in gulf]
            res[f"gulf_val {name}"] = stats([(d, v) for d, v, _ in arr], 10.0)
    Path(out).write_text(json.dumps(res, indent=1) + "\n")
    for k, v in res.items():
        print(f"{k:45s} valid {v['valid_fraction']:.3f} holes {v['internal_hole_fraction']:.4f} "
              f"p1/p5/p50 {v['vv_db_percentiles_1_5_50_95'][:3]} <-40 {v['below_minus40_db']:.4f} "
              f"min {v['min_db']} ENL {v['enl_native_median']} | 20m {v['model_grid_20m']}")


if __name__ == "__main__":
    main(sys.argv[1])
