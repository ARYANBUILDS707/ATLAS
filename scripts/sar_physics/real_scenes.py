"""physics-1 candidates, quality tiers and observation suitability on processed real scenes (D126).

REAL, unlabelled. Exploratory: nothing tuned here, nothing accepted. Uses the noise-retained VV
window (A), its NESZ and incidence (aux.tif) and ERA5 wind interpolated to the acquisition.

  uv run python ../scripts/sar_physics/real_scenes.py NAME PROC_DIR ERA5_NC|- DOC_LON DOC_LAT PROVENANCE_JSON
"""

import json
import sys
from pathlib import Path

import matplotlib
import numpy as np
import rasterio
import xarray as xr
from matplotlib.colors import ListedColormap
from pyproj import Transformer

from atlas_science import sar_physics as ph
from atlas_science import sar_suitability as su

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/evaluation/sar_physics"


def main(name, proc, era5, lon, lat, provenance):
    proc = Path(proc)
    prov = json.loads((proc / "comparison.json").read_text())
    content = (proc / "A_with-noise.tif").read_bytes()
    with rasterio.open(proc / "A_with-noise.tif") as f:
        vv, crs, transform = f.read(1), f.crs, f.transform
        to_wgs = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        r0, c0 = f.index(*Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(lon, lat))
    aux = rasterio.open(proc / "aux.tif").read()
    nesz, inc = aux[1], aux[0]
    valid = np.isfinite(vv) & np.isfinite(nesz)
    wind = None
    acquired = json.loads(Path(provenance).read_text())["acquired_at"].rstrip("Z")
    if era5 != "-":
        ds = xr.open_dataset(era5)
        cx, cy = to_wgs.transform(*rasterio.transform.xy(transform, vv.shape[0] // 2, vv.shape[1] // 2))
        w = ds.interp(valid_time=np.datetime64(acquired), latitude=cy, longitude=cx)
        wind = round(float(np.hypot(w["u10"], w["v10"])), 2)
    suit = su.assess(vv, valid, 10.0, nesz, inc, wind)
    det, mask, inn = ph.extract(content, "sigma0_db", "all_water", nesz_db=nesz)
    quality = ph.assess_candidates(det, mask, inn, nesz, wind)
    yy, xx = np.mgrid[0:vv.shape[0], 0:vv.shape[1]]
    dist = np.hypot(yy - r0, xx - c0) * 10
    for q in quality:
        q["distance_to_documented_location_m"] = round(float(dist[mask == q["rank"]].min()))
    out = OUT / f"real_{name}"
    out.mkdir(parents=True, exist_ok=True)
    feats = [{"type": "Feature",
              "geometry": json.loads(json.dumps(c.geometry)),
              "properties": q | {"detector": det.method_id,
                                 "status": "UNREVIEWED CANDIDATE, not oil; tier is heuristic"}}
             for c, q in zip(det.candidates, quality, strict=True)]
    (out / "physics_candidates.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": feats}, separators=(",", ":")))
    summary = {"scene": name, "data_mode": "real, unlabelled", "documented_location": [lon, lat],
               "wind_ms_era5": wind,
               "suitability": suit.model_dump(mode="json", exclude={"block_classes", "block_margin_db"}),
               "candidates": len(det.candidates), "candidate_quality": quality,
               "flagged_km2": round(float((mask > 0).sum()) * det.pixel_area_m2 / 1e6, 3),
               "runtime_s": det.detector.runtime_s}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    s = 4
    fig, axes = plt.subplots(1, 3, figsize=(18, 6))
    img = np.where(valid, vv, np.nan)[::s, ::s]
    lo, hi = np.nanpercentile(img, [2, 98])
    axes[0].imshow(img, cmap="gray", vmin=lo, vmax=hi)
    axes[0].plot(c0 / s, r0 / s, "c+", ms=14, mew=2)
    axes[0].set_title(f"{name}: VV with noise (real); + documented location")
    cls = suit.pixel_classes(vv.shape, int(round(suit.block_m / 10)))[::s, ::s].astype(float)
    axes[1].imshow(cls, cmap=ListedColormap(["#999999", "#d95f02", "#e6ab02", "#1b9e77"]),
                   vmin=-0.5, vmax=3.5, interpolation="nearest")
    axes[1].set_title(f"suitability: {suit.scene_class} (grey n/a, orange insufficient, "
                      "yellow limited, green suitable)", fontsize=9)
    axes[2].imshow(img, cmap="gray", vmin=lo, vmax=hi)
    colours = {"SUPPORTED": "#1b9e77", "WEAK": "#e6ab02", "UNSUPPORTED": "#d95f02"}
    for q in quality:
        m = (mask == q["rank"])[::s, ::s]
        axes[2].contour(m, levels=[0.5], colors=[colours[q["tier"]]], linewidths=1.5)
    axes[2].plot(c0 / s, r0 / s, "c+", ms=14, mew=2)
    axes[2].set_title("physics-1 candidates by tier (green supported, yellow weak, orange "
                      "unsupported); not oil", fontsize=9)
    for ax in axes:
        ax.set_axis_off()
    fig.tight_layout()
    fig.savefig(out / f"{name}_physics.png", dpi=70)
    print(json.dumps({k: summary[k] for k in ("wind_ms_era5", "candidates", "flagged_km2")}),
          suit.scene_class, suit.fractions, [(q["tier"], q["area_km2"], q["distance_to_documented_location_m"]) for q in quality])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]), float(sys.argv[5]), sys.argv[6])
