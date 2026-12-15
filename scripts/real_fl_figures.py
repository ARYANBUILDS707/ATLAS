"""Figures and a preflight diagnostic for the REAL Florida 2024-08-16 case (D119).

AIS: measured NOAA MarineCadastre reports, segments only between reports <= 30 min apart.
Forcing: MODEL-DERIVED (ERA5 wind, Copernicus Marine currents) on the normalized ATLAS grid.
Preflight: run on a 1 km square at the NOAA MPSR position. This is a DIAGNOSTIC of forcing
coverage only; that square is not an observation and is never uploaded as a slick.

Run from backend/: uv run python ../scripts/real_fl_figures.py OUT_DIR
"""

import csv
import json
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import matplotlib
import numpy as np
import rasterio
import xarray as xr
from matplotlib import pyplot as plt
from rasterio.warp import transform_bounds
from shapely.geometry import box

matplotlib.use("Agg")
ROOT = Path(__file__).resolve().parents[1]
AIS = ROOT / "data/raw/ais_fl_20240816"
SCENE = ROOT / "data/raw/s1_fl_20240816/with-noise"
FORCING = ROOT / "data/raw/forcing_fl_20240816/atlas_forcing.nc"
NOAA = (-(80 + 1 / 60 + 13 / 3600), 27 + 45 / 60 + 33 / 3600)  # MPSR position (slick)
OBSERVED = datetime(2024, 8, 16, 23, 28, 58, tzinfo=UTC)
GAP_S = 1800
CREDIT = ("Contains modified Copernicus Sentinel data 2024. Wind: ERA5 (CC-BY 4.0, Copernicus "
          "Climate Change Service). Currents: E.U. Copernicus Marine Service Information. "
          "AIS: NOAA MarineCadastre (public domain).")


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with rasterio.open(SCENE / "sigma0_vv_vh_db.tif") as data:
        sar = transform_bounds(data.crs, "EPSG:4326", *data.bounds)
    tracks = defaultdict(list)
    with (AIS / "atlas_ais.csv").open() as stream:
        for row in csv.DictReader(stream):
            when = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
            tracks[row["vessel_id"]].append((when, float(row["lon"]), float(row["lat"])))
    figure, axis = plt.subplots(figsize=(8, 8), dpi=110)
    near = 0
    for points in tracks.values():
        points.sort()
        t, x, y = map(np.array, zip(*points, strict=True))
        breaks = np.flatnonzero(np.diff(t) > GAP_S) + 1
        for seg in np.split(np.arange(t.size), breaks):
            axis.plot(x[seg], y[seg], lw=0.4, color="#1f5fa8", alpha=0.5)
        recent = (t >= OBSERVED.timestamp() - 12 * 3600) & (t <= OBSERVED.timestamp())
        near += bool(recent.any() and (np.hypot(x[recent] - NOAA[0], y[recent] - NOAA[1])
                                       < 0.25).any())
    axis.add_patch(plt.Rectangle(sar[:2], sar[2] - sar[0], sar[3] - sar[1], fill=False,
                                 color="red", lw=1.2, label="Sentinel-1 window"))
    axis.plot(*NOAA, "k*", ms=12, label="NOAA MPSR position (possible oil, unconfirmed)")
    axis.set_title(f"Measured AIS 2024-08-16 09:00 to 08-17 01:00 UTC: {len(tracks)} vessels\n"
                   f"{near} vessels reported within ~25 km of the MPSR position in the 12 h before",
                   fontsize=9)
    axis.legend(fontsize=7, loc="lower left")
    axis.set_aspect(1 / np.cos(np.radians(27.8)))
    figure.text(0.01, 0.01, CREDIT, fontsize=5)
    figure.savefig(out / "ais_tracks.png", bbox_inches="tight")
    plt.close(figure)

    data = xr.open_dataset(FORCING)
    at = data.sel(time=np.datetime64("2024-08-16T23:00"))
    figure, axes = plt.subplots(1, 2, figsize=(14, 6.5), dpi=110)
    for axis, (u, v, name) in zip(axes, (("u_wind", "v_wind", "ERA5 10 m wind"),
                                         ("u_current", "v_current", "CMEMS surface current")),
                                  strict=True):
        speed = np.hypot(at[u], at[v])
        mesh = axis.pcolormesh(data.lon, data.lat, speed, shading="nearest", cmap="viridis")
        step = 3
        axis.quiver(data.lon[::step], data.lat[::step], at[u][::step, ::step],
                    at[v][::step, ::step], color="white", scale=None)
        axis.add_patch(plt.Rectangle(sar[:2], sar[2] - sar[0], sar[3] - sar[1], fill=False,
                                     color="red", lw=1.2))
        axis.plot(*NOAA, "r*", ms=10)
        axis.set_title(f"{name} (m/s), 2024-08-16 23:00 UTC, MODEL-DERIVED", fontsize=9)
        plt.colorbar(mesh, ax=axis)
    figure.text(0.01, 0.01, CREDIT, fontsize=6)
    figure.savefig(out / "forcing_vectors.png", bbox_inches="tight")
    plt.close(figure)

    from atlas_science.forcing import NetcdfForcingProvider
    from atlas_science.methodology import approved_config
    from atlas_science.preflight import PreflightFailed, clear

    field = NetcdfForcingProvider(FORCING.read_bytes()).field
    lon, lat = NOAA
    square = box(lon - 0.005, lat - 0.0045, lon + 0.005, lat + 0.0045)
    try:
        report = clear(field, square, OBSERVED, approved_config()).report
        result = {"passed": True, "report": json.loads(report.model_dump_json())
                  if hasattr(report, "model_dump_json") else str(report)}
    except PreflightFailed as failed:
        result = {"passed": False, "reasons": str(failed)}
    result |= {"diagnostic_only": "1 km square at the NOAA MPSR position; not an observation",
               "max_current_ms": float(np.nanmax(np.hypot(data.u_current, data.v_current))),
               "max_wind_ms": float(np.nanmax(np.hypot(data.u_wind, data.v_wind))),
               "vessels": len(tracks)}
    (out / "preflight_diagnostic.json").write_text(json.dumps(result, indent=1, default=str)
                                                   + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "report"}, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
