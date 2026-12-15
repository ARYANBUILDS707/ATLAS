"""Run the selected atlas-sar/v2 model and the baselines on one real scene (D124).

REAL DATA, no labels: exploratory output for analyst review, nothing tuned here and nothing
accepted. Wind (ERA5 u10/v10, interpolated to the acquisition) and SAR texture are quality
diagnostics, never proof of oil.

  uv run python ../scripts/sar_v2/real_scene.py NOISE_REMOVED_DIR WITH_NOISE_DIR ERA5_NC NAME V2

Each detector runs on the input it was built and evaluated for: the baselines on the with-noise
VV+VH window (as in D118), the v2 model on the noise-removed VV band of the same radar window
(its training representation). Diagnostics use each detector's own valid mask.
"""

import json
import sys
from pathlib import Path

import matplotlib
import numpy as np
import rasterio
import xarray as xr
from pyproj import Transformer
from scipy import ndimage

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from evaluate import BOTH, DOCS, VV, detectors  # noqa: E402

from atlas_science.sar import read  # noqa: E402
from atlas_science.sar_experimental import edge_distance  # noqa: E402

LOW_WIND_MS = 3.0  # below this, natural low-backscatter look-alikes are common
HIGH_WIND_MS = 10.0  # above this, slicks are often mixed into the sea and hard to see


def wind_at(era5: xr.Dataset, when: np.datetime64, lon: float, lat: float) -> float:
    w = era5.interp(valid_time=when, latitude=lat, longitude=lon)
    return round(float(np.hypot(w["u10"], w["v10"])), 2)


def main(nr_dir: Path, wn_dir: Path, era5_path: Path, name: str, variant: str) -> None:
    out = DOCS / f"real_{name}"
    out.mkdir(parents=True, exist_ok=True)
    era5 = xr.open_dataset(era5_path)
    inputs = {}
    for key, d, pol in (("noise-removed", nr_dir, VV), ("with-noise", wn_dir, BOTH)):
        raster = d / "sigma0_vv_vh_db.tif"
        prov = json.loads((d / "provenance.json").read_text())
        content = raster.read_bytes()
        data = read(content, "sigma0_db", "all_water", pol)
        with rasterio.open(raster) as src:
            profile, crs = src.profile, src.crs
        inputs[key] = {"content": content, "pol": pol, "data": data, "profile": profile,
                       "prov": prov, "to_wgs": Transformer.from_crs(crs, "EPSG:4326",
                                                                     always_xy=True)}
    base = inputs["with-noise"]
    when = np.datetime64(base["prov"]["acquired_at"].rstrip("Z"))
    cx, cy = rasterio.transform.xy(base["profile"]["transform"], base["profile"]["height"] // 2,
                                   base["profile"]["width"] // 2)
    summary = {"scene": base["prov"]["product_id"], "data_mode": "real, unlabelled",
               "acquired_at": base["prov"]["acquired_at"],
               "inputs": {k: {"raster_sha256": v["prov"]["raster_sha256"],
                              "radar_window": v["prov"].get("radar_window"),
                              "valid_fraction_used": round(float(v["data"].valid.mean()), 4)}
                          for k, v in inputs.items()},
               "scene_centre_wind_ms": wind_at(era5, when, *base["to_wgs"].transform(cx, cy)),
               "detectors": {}}
    plan = {"classical": "with-noise", "classical_x1": "with-noise", "tidetrace": "with-noise",
            f"v2_{variant}": "noise-removed"}
    run = detectors(list(plan))
    step = 4
    vv = np.where(base["data"].valid, base["data"].co_db, np.nan)[::step, ::step]
    lo, hi = np.nanpercentile(vv, [2, 98])
    fig, axes = plt.subplots(1, len(plan) + 1, figsize=(5 * (len(plan) + 1), 5.4))
    axes[0].imshow(vv, cmap="gray", vmin=lo, vmax=hi)
    axes[0].set_title(f"{name}: VV dB, with noise (real)")
    for ax, (det, key) in zip(axes[1:], plan.items(), strict=True):
        inp = inputs[key]
        data, profile, to_wgs = inp["data"], inp["profile"], inp["to_wgs"]
        pixel_m = float(np.sqrt(data.scene.pixel_width_m * data.scene.pixel_height_m))
        distance = edge_distance(data.valid) * pixel_m
        detection, mask = run[det](inp["content"], inp["pol"])
        predicted = mask > 0
        feats, diag = [], []
        for c in detection.candidates:
            region = mask == c.rank
            ring = ndimage.binary_dilation(region, iterations=10) & ~region & data.valid
            inside = region & data.valid
            ys, xs = np.nonzero(region)
            lon, lat = to_wgs.transform(*rasterio.transform.xy(profile["transform"],
                                                                int(ys.mean()), int(xs.mean())))
            wind = wind_at(era5, when, lon, lat)
            flags = []
            if wind < LOW_WIND_MS:
                flags.append("LOW_WIND_LOOKALIKE_RISK")
            if wind > HIGH_WIND_MS:
                flags.append("HIGH_WIND")
            near = float((distance[region] <= 500).mean())
            if near > 0.5:
                flags.append("BORDER_INFLUENCED")
            hull = c.area_m2 / 1e6
            row = {"rank": c.rank, "area_km2": round(hull, 3),
                   "mean_contrast_db": round(c.mean_contrast_db, 2),
                   "inside_std_db": round(float(data.co_db[inside].std()), 2) if inside.any() else None,
                   "ring_std_db": round(float(data.co_db[ring].std()), 2) if ring.any() else None,
                   "fraction_within_500m_of_no_data": round(near, 3),
                   "era5_wind_ms": wind, "flags": flags}
            diag.append(row)
            feats.append({"type": "Feature", "geometry": c.geometry,
                          "properties": row | {"detector": detection.method_id, "input": key,
                                               "status": "UNREVIEWED CANDIDATE, not oil"}})
        (out / f"{det}_candidates.geojson").write_text(json.dumps(
            {"type": "FeatureCollection", "features": feats}))
        edge = {k: round(float(predicted[sel & data.valid].mean()), 5) if (sel & data.valid).any()
                else None for k, sel in (("within_500m", distance <= 500),
                                         ("500m_5km", (distance > 500) & (distance <= 5000)),
                                         ("beyond_5km", distance > 5000))}
        summary["detectors"][det] = {
            "method_id": detection.method_id, "input": key,
            "candidates": len(detection.candidates),
            "flagged_km2": round(float(predicted.sum()) * detection.pixel_area_m2 / 1e6, 3),
            "flagged_fraction_by_distance_to_no_data": edge,
            "runtime_s": detection.detector.runtime_s if detection.detector else None,
            "candidate_diagnostics": diag}
        if det.startswith("v2_"):
            p2 = profile | {"count": 1, "dtype": "uint8", "nodata": 255, "compress": "deflate"}
            with rasterio.open(out / f"{det}_mask.tif", "w", **p2) as dst:
                dst.write(np.where(data.valid, predicted.astype(np.uint8), 255).astype(np.uint8), 1)
        shown = predicted[::step, ::step]
        h, w = min(shown.shape[0], vv.shape[0]), min(shown.shape[1], vv.shape[1])
        ax.imshow(vv, cmap="gray", vmin=lo, vmax=hi)
        ax.imshow(np.ma.masked_where(~shown[:h, :w], shown[:h, :w]), cmap="autumn", alpha=0.7)
        ax.set_title(f"{det} ({key}): {len(detection.candidates)} candidates")
    for ax in axes:
        ax.set_axis_off()
    fig.suptitle(f"{name}: unlabelled real scene; candidates are for review, not oil")
    fig.tight_layout()
    fig.savefig(out / f"{name}_overlay.png", dpi=80)
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps({d: {k: v for k, v in s.items() if k != "candidate_diagnostics"}
                      for d, s in summary["detectors"].items()}, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5])
