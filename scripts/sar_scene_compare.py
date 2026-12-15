"""Run original and experimental SAR detectors on one real scene; write masks, candidate GeoJSON,
diagnostics and figures (final sprint, D118). REAL DATA in, detector output out; nothing tuned here.

Run from backend/:
  uv run python ../scripts/sar_scene_compare.py SCENE_TIF OUT_DIR NAME [detector ...]
Detectors: classical, pretrained, or any VARIANTS key of scripts/evaluation/sar_experimental_eval.py.
"""

import json
import sys
from pathlib import Path

import matplotlib
import numpy as np
import rasterio

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent / "evaluation"))
import sar_experimental_eval as ev  # noqa: E402
from atlas_science import sar_model  # noqa: E402
from atlas_science.sar import read  # noqa: E402
from atlas_science.sar_experimental import edge_distance  # noqa: E402


def edge_stats(predicted: np.ndarray, valid: np.ndarray, pixel_m: float) -> dict:
    distance = edge_distance(valid) * pixel_m
    out = {}
    for name, sel in (("within_500m", distance <= 500), ("500m_5km", (distance > 500) &
                                                         (distance <= 5000)),
                      ("beyond_5km", distance > 5000)):
        sel = sel & valid
        out[name] = {"valid_pixels": int(sel.sum()),
                     "flagged_fraction": float(predicted[sel].mean()) if sel.any() else None}
    return out


def main(scene: Path, out: Path, name: str, detectors: list[str]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    content = scene.read_bytes()
    data = read(content, "sigma0_db", "all_water", ev.BOTH)
    loaded = sar_model.load(ev.nga.MODEL)
    summary = {"scene": str(scene.name), "name": name, "data_mode": "real",
               "valid_fraction": float(data.valid.mean()), "median_db": data.median_db,
               "detectors": {}}
    step = 4
    vv = np.where(data.valid, data.co_db, np.nan)[::step, ::step]
    lo, hi = np.nanpercentile(vv, [2, 98])
    fig, axes = plt.subplots(1, len(detectors) + 1, figsize=(5 * (len(detectors) + 1), 5.4))
    axes[0].imshow(vv, cmap="gray", vmin=lo, vmax=hi)
    axes[0].set_title(f"{name}: VV sigma0 dB (real)")
    for ax, det in zip(axes[1:], detectors, strict=True):
        kind, variant = ev.VARIANTS[det]
        detection, predicted = ev.run(kind, variant, content, loaded)
        features = [{"type": "Feature", "geometry": c.geometry,
                     "properties": {"rank": c.rank, "area_m2": round(c.area_m2),
                                    "mean_contrast_db": round(c.mean_contrast_db, 3),
                                    "mean_probability": c.mean_probability,
                                    "touches_invalid_edge": c.touches_invalid_edge,
                                    "detector": detection.method_id,
                                    "status": "CANDIDATE - analyst review required"}}
                    for c in detection.candidates]
        (out / f"{det}_candidates.geojson").write_text(json.dumps(
            {"type": "FeatureCollection", "features": features}))
        info = detection.detector
        summary["detectors"][det] = {
            "method_id": detection.method_id, "experimental": info.experimental,
            "candidates": len(detection.candidates),
            "flagged_pixels": int(predicted.sum()),
            "flagged_fraction_of_valid": float(predicted[data.valid].mean()),
            "edge_profile": edge_stats(predicted, data.valid, data.scene.pixel_width_m),
            "candidate_areas_km2": [round(c.area_m2 / 1e6, 3) for c in detection.candidates],
            "diagnostics": (info.inference or {}).get("candidate_diagnostics"),
            "runtime_s": info.runtime_s, "tiles": info.tiles,
        }
        ax.imshow(vv, cmap="gray", vmin=lo, vmax=hi)
        overlay = np.ma.masked_where(~predicted[::step, ::step], predicted[::step, ::step])
        ax.imshow(overlay, cmap="autumn", alpha=0.7, interpolation="nearest")
        ax.set_title(f"{det}: {len(detection.candidates)} candidates")
        print(det, summary["detectors"][det]["candidates"],
              summary["detectors"][det]["edge_profile"], flush=True)
    for ax in axes:
        ax.set_xticks([]), ax.set_yticks([])
    fig.suptitle("Contains modified Copernicus Sentinel data 2024/2023. Candidates are not "
                 "confirmed oil.", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / f"{name}_detectors.png", dpi=90)
    (out / f"{name}_summary.json").write_text(json.dumps(summary, indent=1) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4:])
