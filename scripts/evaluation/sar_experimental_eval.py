"""Score original and experimental SAR detectors on a registered NGA-Spill split (D118).

  uv run python ../scripts/evaluation/sar_experimental_eval.py SPLIT CACHE OUT_JSON [variant ...]

SPLIT is `development` or `heldout` (from docs/evaluation/sar_experimental/splits.json). Variant
names are keys of VARIANTS. The held-out split may only be run with the frozen selection recorded in
docs/evaluation/sar_experimental/selection.json, which must exist first.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import rasterio

sys.path.insert(0, str(Path(__file__).parent))
import sar_nga_spill as nga  # noqa: E402
from atlas_science import sar_experimental as x  # noqa: E402
from atlas_science import sar_model  # noqa: E402
from atlas_science.sar import extract  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs/evaluation/sar_experimental"
BOTH = nga.BOTH

VARIANTS = {
    "classical": ("classical_original", None),
    "pretrained": ("pretrained_original", None),
    "cx_default": ("classical_x", x.ClassicalVariant()),
    "cx_median3_single": ("classical_x", x.ClassicalVariant(speckle="median3", scales_m=(5000.0,),
                                                            grow_db=None)),
    "cx_median5_single": ("classical_x", x.ClassicalVariant(scales_m=(5000.0,), grow_db=None)),
    "cx_lee_single": ("classical_x", x.ClassicalVariant(speckle="lee7", scales_m=(5000.0,),
                                                        grow_db=None)),
    "cx_multiscale_nogrow": ("classical_x", x.ClassicalVariant(grow_db=None)),
    "cx_multiscale_detrend": ("classical_x", x.ClassicalVariant(range_detrend=True)),
    "px_support": ("pretrained_x", x.ModelVariant()),
    "px_support_dense": ("pretrained_x", x.ModelVariant(stride_px=256)),
    "px_nearest_fill": ("pretrained_x", x.ModelVariant(fill="nearest_valid")),
    "px_scene_offset": ("pretrained_x", x.ModelVariant(scene_offset=True)),
    "px_detrend": ("pretrained_x", x.ModelVariant(range_detrend=True)),
}


def run(kind, variant, content, loaded):
    if kind == "classical_original":
        d, m = extract(content, "sigma0_db", "all_water", polarizations=BOTH)
    elif kind == "pretrained_original":
        d, m, _ = sar_model.segment(content, "sigma0_db", "all_water", BOTH, loaded)
    elif kind == "classical_x":
        d, m = x.extract(content, "sigma0_db", "all_water", BOTH, variant)
    else:
        d, m, _ = x.segment(content, "sigma0_db", "all_water", BOTH, loaded, variant)
    return d, m > 0


def main(split: str, cache: Path, out: Path, names: list[str]) -> None:
    record = json.loads((DOCS / "splits.json").read_text())
    if split == "heldout":
        selection = json.loads((DOCS / "selection.json").read_text())
        if sorted(names) != sorted(selection["evaluate_on_heldout"]):
            raise SystemExit("held-out runs only the frozen selection")
    loaded = sar_model.load(nga.MODEL)
    totals = {n: {"tp": 0, "fp": 0, "fn": 0, "tn": 0} for n in names}
    extra = {n: {"candidates": 0, "seconds": [], "alarms": 0} for n in names}
    tiles, clean, area_km2 = [], 0, 0.0
    for image, mask in record[split]:
        content = (cache / image).read_bytes()
        with rasterio.open(cache / mask) as data:
            truth = data.read(1) == 1
        clean += not truth.any()
        row = {"image": image, "oil_pixels": int(truth.sum()), "pixels": int(truth.size)}
        for n in names:
            kind, variant = VARIANTS[n]
            started = time.perf_counter()
            d, predicted = run(kind, variant, content, loaded)
            extra[n]["seconds"].append(time.perf_counter() - started)
            c = nga.counts(predicted, truth)
            for k in c:
                totals[n][k] += c[k]
            extra[n]["candidates"] += len(d.candidates)
            extra[n]["alarms"] += int(not truth.any() and predicted.any())
            row[n] = c | {"candidates": len(d.candidates)}
        area_km2 += row["pixels"] * d.pixel_area_m2 / 1e6
        tiles.append(row)
        print(len(tiles), image, {n: (row[n]["tp"], row[n]["fp"]) for n in names}, flush=True)
    result = {
        "split": split, "tiles": len(tiles), "tiles_without_oil": clean,
        "scene_area_km2": round(area_km2, 1),
        "variants": {n: VARIANTS[n][1].model_dump() if VARIANTS[n][1] else "original"
                     for n in names},
        "pixel_totals": totals,
        "metrics": {n: nga.metrics(totals[n]) for n in names},
        "false_positive_burden": {n: {
            "fp_pixels": totals[n]["fp"],
            "fp_fraction_of_non_oil": totals[n]["fp"] / max(1, totals[n]["fp"] + totals[n]["tn"]),
            "candidates": extra[n]["candidates"],
            "candidates_per_1000_km2": round(1000 * extra[n]["candidates"] / area_km2, 2),
            "alarm_tiles_without_oil": f"{extra[n]['alarms']}/{clean}"} for n in names},
        "median_seconds": {n: round(float(np.median(extra[n]["seconds"])), 3) for n in names},
        "per_tile": tiles,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: result[k] for k in ("metrics", "false_positive_burden",
                                             "median_seconds")}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:] or list(VARIANTS))
