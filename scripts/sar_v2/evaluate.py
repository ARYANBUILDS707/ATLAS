"""Score SAR detectors on the frozen sar_v2 samples (D124).

  uv run python ../scripts/sar_v2/evaluate.py [--support=common|vv] DATASET OUT_JSON DETECTOR ...

--support=common (default) scores only pixels where every band is finite, so dual-polarization
detectors are not credited for areas where they had no input (noise-removed VH is often invalid
over dark water). --support=vv scores VV-finite pixels, for VV-only detectors.

DATASET: garcia_val | garcia_test | nga_heldout | gulf_val | gulf_test.
DETECTOR: classical | classical_x1 | tidetrace | v2_tinyunet | v2_unet_effb0.

Every detector is scored on its candidate mask (shared ATLAS candidate steps, 0.25 km2 minimum),
as in D103 and D118. Pixel metrics are micro totals over labelled pixels. `garcia_test` and
`gulf_test` run only after docs/evaluation/sar_v2/selection.json exists, and only for the
detectors it lists. TideTrace needs VH and is not run on VV-only samples.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image

from atlas_science import sar_experimental as x
from atlas_science import sar_model, sar_v2
from atlas_science.sar import Polarizations, SarError, extract

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs/evaluation/sar_v2"
RAW = ROOT / "data/raw"
MODELS = ROOT / "models/sar_v2"
VV, BOTH = Polarizations(vv=1), Polarizations(vv=1, vh=2)
HELD_OUT = {"garcia_test", "gulf_test", "nga_heldout"}


def samples(dataset):
    """Yield (id, group, content, polarizations, oil, labelled, look_alike_ids)."""
    if dataset.startswith("garcia"):
        split = json.loads((DOCS / "splits.json").read_text())["garcia"][dataset.split("_")[1]]
        for tile in split["tiles"]:
            path = RAW / "garcia/derived_nodata" / f"{tile}.tif"
            oil = np.asarray(Image.open(RAW / "garcia/IMAGES/LABELS-1D" / f"{tile}_1D.png")) > 0
            yield tile, tile.split("_TILE")[0], path.read_bytes(), VV, oil, np.ones_like(oil), None
    elif dataset == "nga_heldout":
        split = json.loads((ROOT / "docs/evaluation/sar_experimental/splits.json").read_text())
        for image, mask in split["heldout"]:
            with rasterio.open(RAW / "nga_spill" / mask) as data:
                oil = data.read(1) == 1
            yield image, image.split("/")[0], (RAW / "nga_spill" / image).read_bytes(), BOTH, \
                oil, np.ones_like(oil), None
    else:
        split = json.loads((DOCS / "splits.json").read_text())["gulf"][dataset.split("_")[1]]
        for name in split["windows"]:
            d = RAW / "gulfoilsar/windows" / name
            with rasterio.open(d / "labels.tif") as data:
                cls, ids = data.read(1), data.read(2)
            yield name, name, (d / "sigma0_vv_vh_db.tif").read_bytes(), BOTH, cls == 1, \
                cls != 255, np.where(cls == 0, ids, 0)


def _finite(content: bytes, support: str) -> np.ndarray:
    """Scored pixels: VV finite ("vv") or every band finite ("common", the pixels on which every
    detector, including the dual-polarization ones, has input)."""
    with rasterio.MemoryFile(content) as mem, mem.open() as data:
        bands = data.read() if support == "common" else data.read(1)[None]
        nodata = data.nodata
    ok = np.isfinite(bands)
    if nodata is not None and np.isfinite(nodata):
        ok &= bands != nodata
    return ok.all(0)


def detectors(names):
    out = {}
    for n in names:
        if n == "tidetrace":
            loaded = sar_model.load(ROOT / "models/tidetrace-oil-unet" / sar_model.CARD.revision
                                    / "oil_unet_best.pt")
            out[n] = lambda c, p, m=loaded: (None if p.vh is None else
                                             sar_model.segment(c, "sigma0_db", "all_water", p, m)[:2])
        elif n.startswith("v2_"):
            arch = n[3:]
            pin = json.loads((DOCS / f"train_{arch}.json").read_text())["checkpoint_sha256"]
            loaded = sar_v2.load(MODELS / f"{arch}.pt", expected_sha256=pin)
            out[n] = lambda c, p, m=loaded: sar_v2.segment(c, "sigma0_db", "all_water",
                                                           Polarizations(vv=1), m)[:2]
        elif n == "classical":
            out[n] = lambda c, p: extract(c, "sigma0_db", "all_water", polarizations=p)
        elif n == "classical_x1":
            out[n] = lambda c, p: x.extract(c, "sigma0_db", "all_water", p, x.ClassicalVariant())
        elif n == "classical_vv":  # supplementary: same detector, VV only
            out[n] = lambda c, p: extract(c, "sigma0_db", "all_water", polarizations=VV)
        elif n == "classical_x1_vv":
            out[n] = lambda c, p: x.extract(c, "sigma0_db", "all_water", VV, x.ClassicalVariant())
        else:
            raise SystemExit(f"unknown detector {n}")
    return out


def metrics(c):
    tp, fp, fn = c["tp"], c["fp"], c["fn"]
    return {"iou": tp / max(1, tp + fp + fn), "precision": tp / max(1, tp + fp),
            "recall": tp / max(1, tp + fn), "dice": 2 * tp / max(1, 2 * tp + fp + fn)}


def bootstrap(rows, name, key, n=2000, seed=0):
    """95% interval of micro IoU, resampling `key` groups (tiles or acquisitions)."""
    groups = {}
    for r in rows:
        if name in r:
            g = groups.setdefault(r[key], np.zeros(3))
            g += [r[name]["tp"], r[name]["fp"], r[name]["fn"]]
    arr = np.array(list(groups.values()))
    if len(arr) < 2:
        return None
    rng = np.random.default_rng(seed)
    pick = arr[rng.integers(0, len(arr), (n, len(arr)))].sum(1)
    iou = pick[:, 0] / np.maximum(1, pick.sum(1))
    return [round(float(v), 4) for v in np.percentile(iou, [2.5, 97.5])] + [len(arr)]


def main(dataset, out, names, support="common"):
    if dataset in HELD_OUT:
        frozen = json.loads((DOCS / "selection.json").read_text())["evaluate_on_heldout"]
        if any(n not in frozen and not n.endswith("_vv") for n in names):
            raise SystemExit("held-out runs only the frozen selection (plus VV-only supplements)")
    run = detectors(names)
    totals = {n: {"tp": 0, "fp": 0, "fn": 0, "tn": 0} for n in names}
    extra = {n: {"seconds": [], "candidates": 0, "missed_oil_scenes": 0, "oil_scenes": 0,
                 "lookalike_polys_hit": 0, "lookalike_fp_m2": 0.0, "edge_fp": 0,
                 "lookalike_fp_px": 0} for n in names}
    rows, lookalike_polys, area_km2, ineligible, lookalike_px = [], 0, 0.0, [], 0
    for sid, group, content, pol, oil, labelled, la_ids in samples(dataset):
        labelled = labelled & _finite(content, support)  # invalid pixels are never scored
        row = {"id": sid, "group": group, "oil_pixels": int(oil.sum()),
               "labelled_pixels": int(labelled.sum())}
        outputs, refused = {}, {}
        for n in names:  # a sample any detector refuses is ineligible for all of them
            started = time.perf_counter()
            try:
                outputs[n] = (run[n](content, pol), time.perf_counter() - started)
            except SarError as error:
                refused[n] = error.reason
        if refused:
            ineligible.append({"id": sid, "refused": refused})
            print("INELIGIBLE", sid, refused, flush=True)
            continue
        polys = np.unique(la_ids[la_ids > 0]) if la_ids is not None else []
        lookalike_polys += len(polys)
        if la_ids is not None:
            lookalike_px += int(((la_ids > 0) & labelled).sum())
        h, w = oil.shape
        edge = np.zeros_like(oil)
        edge[:32], edge[-32:], edge[:, :32], edge[:, -32:] = True, True, True, True
        for n in names:
            result, seconds = outputs[n]
            if result is None:
                continue
            d, mask = result
            extra[n]["seconds"].append(seconds)
            pred = mask > 0
            c = {"tp": int((pred & oil & labelled).sum()), "fp": int((pred & ~oil & labelled).sum()),
                 "fn": int((~pred & oil & labelled).sum()),
                 "tn": int((~pred & ~oil & labelled).sum())}
            for k in c:
                totals[n][k] += c[k]
            e = extra[n]
            e["candidates"] += len(d.candidates)
            e["edge_fp"] += int((pred & ~oil & labelled & edge).sum())
            if oil.any():
                e["oil_scenes"] += 1
                e["missed_oil_scenes"] += int(not (pred & oil).any())
            for pid in polys:
                region = la_ids == pid
                if (pred & region).any():
                    e["lookalike_polys_hit"] += 1
                e["lookalike_fp_m2"] += float((pred & region).sum() * d.pixel_area_m2)
                e["lookalike_fp_px"] += int((pred & region & labelled).sum())
            row[n] = c | {"candidates": len(d.candidates)}
            pixel_area = d.pixel_area_m2
        area_km2 += row["labelled_pixels"] * pixel_area / 1e6
        rows.append(row)
        print(len(rows), sid, {n: (row[n]["tp"], row[n]["fp"]) for n in names if n in row},
              flush=True)
    result = {
        "dataset": dataset, "samples": len(rows), "scored_support": support,
        "groups": len({r["group"] for r in rows}), "labelled_area_km2": round(area_km2, 2),
        "pixel_totals": totals,
        "metrics": {n: {k: round(v, 4) for k, v in metrics(totals[n]).items()} for n in names},
        "iou_95ci_tiles": {n: bootstrap(rows, n, "id") for n in names},
        "iou_95ci_groups": {n: bootstrap(rows, n, "group") for n in names},
        "false_alarms": {n: {
            "fp_pixels": totals[n]["fp"],
            "fp_fraction_of_labelled_non_oil": round(
                totals[n]["fp"] / max(1, totals[n]["fp"] + totals[n]["tn"]), 5),
            "fp_pixels_within_32px_of_tile_edge": extra[n]["edge_fp"],
            "lookalike_polygons_hit": f"{extra[n]['lookalike_polys_hit']}/{lookalike_polys}",
            "lookalike_fp_km2": round(extra[n]["lookalike_fp_m2"] / 1e6, 3),
            "lookalike_fp_fraction": round(extra[n]["lookalike_fp_px"] / max(1, lookalike_px), 5),
            "missed_oil_scenes": f"{extra[n]['missed_oil_scenes']}/{extra[n]['oil_scenes']}",
            "candidates": extra[n]["candidates"]} for n in names},
        "median_seconds": {n: round(float(np.median(extra[n]["seconds"])), 3)
                           if extra[n]["seconds"] else None for n in names},
        "ineligible_samples": ineligible,
        "lookalike_pixels": lookalike_px,
        "not_run": {n: "needs VH" for n in names if not extra[n]["seconds"]},
        "per_sample": rows,
    }
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: result[k] for k in ("metrics", "iou_95ci_groups", "false_alarms",
                                             "median_seconds")}, indent=1))


if __name__ == "__main__":
    args = sys.argv[1:]
    mode = "common"
    if args and args[0].startswith("--support="):
        mode = args.pop(0).split("=", 1)[1]
    main(args[0], args[1], args[2:], mode)
