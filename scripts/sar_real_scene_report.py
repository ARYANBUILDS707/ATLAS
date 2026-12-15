"""Run both detectors on one real Sentinel-1 window and write the figures and records (M4.2, Task F).

REAL data, no labels: the outputs show that inference runs and where it puts candidates. They are
not accuracy. Inputs come from fetch_sentinel1_grd_window.py; outputs go to OUT_DIR:

  original_vv.png, original_vh.png   sigma0 dB, 2-98 percentile stretch, every 3rd pixel (display)
  predicted_mask.png                 model oil class (red), invalid pixels grey
  overlay.png                        VV with model oil pixels and both detectors' candidates
  candidates.geojson                 candidates of both detectors, with detector and metrics
  characterization.json              existing slick characterization of every candidate
  run.json                           detector records, runtime, peak memory, provenance

Run from backend/: uv run python ../scripts/sar_real_scene_report.py SCENE_DIR OUT_DIR
"""

import json
import resource
import sys
import time
from pathlib import Path

import matplotlib
import numpy as np
import rasterio
from matplotlib import pyplot as plt
from pyproj import Transformer
from shapely.geometry import shape

from atlas_science import sar_model
from atlas_science.geometry import characterize, parse_geometry
from atlas_science.sar import Polarizations, extract

matplotlib.use("Agg")
ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "models/tidetrace-oil-unet" / sar_model.CARD.revision / sar_model.CARD.file
BOTH = Polarizations(vv=1, vh=2)


def stretched(values: np.ndarray) -> tuple[float, float]:
    finite = values[np.isfinite(values)]
    return float(np.percentile(finite, 2)), float(np.percentile(finite, 98))


def outlines(ax, candidates, affine, crs, colour, style):
    to_raster = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    inverse = ~affine
    for candidate in candidates:
        polygon = shape(candidate.geometry)
        for part in getattr(polygon, "geoms", [polygon]):
            x, y = to_raster.transform(*part.exterior.xy)
            col, row = inverse * (np.asarray(x), np.asarray(y))
            ax.plot(col, row, style, color=colour, linewidth=0.8)


def main(scene: Path, out: Path) -> None:
    raster = scene / "sigma0_vv_vh_db.tif"
    provenance = json.loads((scene / "provenance.json").read_text())
    content = raster.read_bytes()
    with rasterio.open(raster) as data:
        vv, vh = data.read(1), data.read(2)
        affine, crs = data.transform, data.crs
    out.mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    loaded = sar_model.load(MODEL)
    model, model_mask, classes = sar_model.segment(content, "sigma0_db", "all_water", BOTH, loaded)
    model_s = time.perf_counter() - started
    started = time.perf_counter()
    classical, _ = extract(content, "sigma0_db", "all_water", polarizations=BOTH)
    classical_s = time.perf_counter() - started
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (
        1e6 if sys.platform == "darwin" else 1e3)

    for name, band in (("original_vv.png", vv), ("original_vh.png", vh)):
        low, high = stretched(band)
        plt.imsave(out / name, np.nan_to_num(band, nan=low)[::3, ::3], cmap="gray", vmin=low,
                   vmax=high)
    colours = np.zeros((*classes.shape, 4))
    colours[classes == 1] = (0.9, 0.24, 0.16, 1)
    colours[classes == 255] = (0.5, 0.5, 0.5, 1)
    colours[classes == 0] = (0.05, 0.08, 0.14, 1)
    plt.imsave(out / "predicted_mask.png", colours)

    figure, axis = plt.subplots(figsize=(10, 10), dpi=110)
    low, high = stretched(vv)
    axis.imshow(vv, cmap="gray", vmin=low, vmax=high)
    oil = np.ma.masked_where(classes != 1, classes)
    axis.imshow(oil, cmap=matplotlib.colors.ListedColormap([(0.9, 0.24, 0.16)]), alpha=0.45)
    outlines(axis, model.candidates, affine, crs, "#ffb000", "-")
    outlines(axis, classical.candidates, affine, crs, "#35c0ff", "--")
    axis.set_title(f"{provenance['product_id']}\n{provenance['acquired_at']}  VV sigma0 dB | "
                   f"red: model oil class | orange: model candidates ({len(model.candidates)}) | "
                   f"blue dashed: classical candidates ({len(classical.candidates)})", fontsize=8)
    axis.set_axis_off()
    figure.text(0.01, 0.01, f"{provenance['license']} Model: {sar_model.CARD.name} "
                f"({sar_model.CARD.licence}). Candidates for review, not confirmed oil.",
                fontsize=6)
    figure.savefig(out / "overlay.png", bbox_inches="tight")
    plt.close(figure)

    features, characterized = [], []
    for kind, detection in (("pretrained", model), ("classical", classical)):
        for candidate in detection.candidates:
            metrics = characterize(parse_geometry(candidate.geometry))
            properties = {"detector": kind, "method_id": detection.method_id,
                          "rank": candidate.rank, "area_m2": candidate.area_m2,
                          "mean_contrast_db": candidate.mean_contrast_db,
                          "mean_probability": candidate.mean_probability,
                          "touches_invalid_edge": candidate.touches_invalid_edge,
                          "status": "candidate for analyst review, not confirmed oil"}
            features.append({"type": "Feature", "geometry": candidate.geometry,
                             "properties": properties})
            characterized.append(properties | {"characterization": metrics.model_dump()})
    (out / "candidates.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": features}) + "\n")
    (out / "characterization.json").write_text(json.dumps(characterized, indent=1) + "\n")
    record = {
        "data_mode": "real", "scene": provenance,
        "pretrained": model.detector.model_dump(mode="json") | {
            "candidates": len(model.candidates), "valid_fraction": model.valid_fraction,
            "wall_s_including_load": round(model_s, 3)},
        "classical": {"method_id": classical.method_id, "candidates": len(classical.candidates),
                      "wall_s": round(classical_s, 3)},
        "process_peak_rss_mb": round(peak_mb, 1),
        "labels": "none: no ground truth exists for this scene; nothing here is accuracy",
    }
    (out / "run.json").write_text(json.dumps(record, indent=1) + "\n")
    print(json.dumps({"model_candidates": len(model.candidates),
                      "classical_candidates": len(classical.candidates),
                      "model_runtime_s": model.detector.runtime_s, "model_wall_s": model_s,
                      "tiles": model.detector.tiles, "peak_rss_mb": peak_mb,
                      "oil_pixels": model.detector.model["oil_pixels"],
                      "valid_pixels": int((classes != 255).sum())}, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
