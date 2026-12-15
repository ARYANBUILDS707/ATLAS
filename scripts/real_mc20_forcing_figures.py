"""Figures of the REAL MC20 forcing: wind and current vectors, coverage, water/land/no-data mask.

These fields are MODEL-DERIVED (ERA5 reanalysis wind; Copernicus Marine ocean analysis currents),
not measurements. Shown on the normalized ATLAS grid (1/12 degree), as used by the investigation.

Run from backend/: uv run python ../scripts/real_mc20_forcing_figures.py OUT_DIR
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import matplotlib
import numpy as np
import xarray as xr
from matplotlib import pyplot as plt
from matplotlib.colors import ListedColormap

matplotlib.use("Agg")
ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/forcing_mc20"
SAR = (-89.0928, 28.8311, -88.8475, 29.0485)
MC20 = (-88.97, 28.94)
REQUIRED = (-89.84, 28.17, -88.10, 29.71)  # preflight domain for a small slick at MC20 (84.4 km)
CREDIT = ("Wind: ERA5 (CC-BY 4.0, contains modified Copernicus Climate Change Service information "
          "2023). Currents: E.U. Copernicus Marine Service Information. MODEL-DERIVED fields.")


def rect(axis, bounds, style, label):
    w, s, e, n = bounds
    axis.plot([w, e, e, w, w], [s, s, n, n, s], style, lw=1.4, label=label)


def frame(axis, data):
    axis.set_xlim(float(data.lon[0]) - 0.05, float(data.lon[-1]) + 0.05)
    axis.set_ylim(float(data.lat[0]) - 0.05, float(data.lat[-1]) + 0.05)
    axis.set_aspect(1 / np.cos(np.radians(29)))
    rect(axis, SAR, "r-", "SAR window")
    axis.plot(*MC20, "k*", ms=10, label="MC20 (approx.)")


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    data = xr.open_dataset(RAW / "atlas_forcing_v2.nc", engine="scipy")
    old = xr.open_dataset(RAW / "atlas_forcing.nc", engine="scipy")
    water = data.water_mask.values.astype(bool)
    lon, lat = np.meshgrid(data.lon.values, data.lat.values)
    picks = [np.datetime64("2023-09-23T12:00"), np.datetime64("2023-09-24T00:00")]

    for kind, (u, v), unit, scale in (("wind", ("u_wind", "v_wind"), "m/s", 80),
                                      ("current", ("u_current", "v_current"), "m/s", 10)):
        figure, axes = plt.subplots(1, 2, figsize=(14, 6.5), dpi=110)
        for axis, when in zip(axes, picks, strict=True):
            k = int(np.argmin(np.abs(data.time.values - when)))
            uu, vv = data[u].values[k], data[v].values[k]
            speed = np.hypot(uu, vv)
            mesh = axis.pcolormesh(data.lon, data.lat, np.ma.masked_invalid(speed),
                                   cmap="viridis", shading="nearest")
            step = 2
            axis.quiver(lon[::step, ::step], lat[::step, ::step], uu[::step, ::step],
                        vv[::step, ::step], scale=scale, width=0.002, color="white")
            frame(axis, data)
            axis.set_title(f"{kind} at {str(data.time.values[k])[:16]} UTC", fontsize=9)
            figure.colorbar(mesh, ax=axis, label=f"speed ({unit})", shrink=0.8)
        axes[0].legend(loc="lower left", fontsize=7)
        figure.suptitle(f"MODEL-DERIVED {kind} field on the ATLAS grid (1/12 degree; land blank)",
                        fontsize=10)
        figure.text(0.01, 0.01, CREDIT, fontsize=7)
        figure.savefig(out / f"{kind}_vectors.png", bbox_inches="tight")
        plt.close(figure)

    # Water / land / no-data, and the nodes the earlier normalization had wrongly lost.
    valid = data.valid_mask.values.astype(bool)
    lost = water & ~old.valid_mask.values.astype(bool).all(axis=0)
    classes = np.where(~water, 0, np.where(valid.all(axis=0), 1, 2))
    classes = np.where(lost & valid.all(axis=0), 3, classes)
    figure, axis = plt.subplots(figsize=(8, 7.5), dpi=110)
    colours = ListedColormap(["#8c6d46", "#1f5fa8", "#d62728", "#f0c000"])
    axis.pcolormesh(data.lon, data.lat, classes, cmap=colours, vmin=-0.5, vmax=3.5,
                    shading="nearest")
    frame(axis, data)
    rect(axis, REQUIRED, "w--", "preflight domain, small slick at MC20")
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in colours.colors]
    labels = [f"land ({int((~water).sum())} nodes: currents never present)",
              f"water, valid at all {data.sizes['time']} times",
              f"water with missing values ({int((classes == 2).sum())})",
              f"water recovered by the adapter fix ({int((classes == 3).sum())})"]
    axis.legend(handles + axis.get_legend_handles_labels()[0][:0], labels, loc="lower left",
                fontsize=7)
    axis.set_title("Forcing mask (normalized atlas_forcing_v2.nc)", fontsize=10)
    figure.text(0.01, 0.01, CREDIT, fontsize=6)
    figure.savefig(out / "forcing_mask.png", bbox_inches="tight")
    plt.close(figure)

    # Coverage: every domain, and time coverage against the required window.
    ais = json.loads((ROOT / "docs/evaluation/real_mc20/ais_manifest.json").read_text())["box"]
    figure, (left, right) = plt.subplots(1, 2, figsize=(14, 6), dpi=110,
                                         gridspec_kw={"width_ratios": [1.1, 1]})
    left.pcolormesh(data.lon, data.lat, water, cmap=ListedColormap(["#8c6d46", "#cfe3f5"]),
                    shading="nearest")
    frame(left, data)
    rect(left, (data.lon.values[0], data.lat.values[0], data.lon.values[-1],
                data.lat.values[-1]), "b-", "forcing grid (currents)")
    rect(left, (-91.0, 27.0, -87.0, 30.75), "c:", "ERA5 request")
    rect(left, (ais["min_lon"], ais["min_lat"], ais["max_lon"], ais["max_lat"]), "m--",
         "AIS subset")
    rect(left, REQUIRED, "k--", "preflight domain, small slick at MC20")
    left.set_xlim(-91.2, -86.8)
    left.set_ylim(26.8, 30.9)
    left.legend(loc="lower left", fontsize=7)
    left.set_title("Spatial coverage", fontsize=10)
    observed = datetime(2023, 9, 24, 0, 2, 27, tzinfo=UTC).timestamp()
    hours = lambda t: (t.astype("datetime64[s]").astype(float) - observed) / 3600  # noqa: E731
    for row, (label, times) in enumerate((
        ("ERA5 wind (hourly)", xr.open_dataset(RAW / "era5_u10_v10.nc").valid_time.values),
        ("currents (hourly means)", xr.open_dataset(RAW / "cmems_uo_vo.nc").time.values),
        ("ATLAS forcing", data.time.values),
    )):
        right.plot(hours(times), np.full(len(times), row), "|", ms=14)
        right.text(-13.8, row + 0.25, label, fontsize=8)
    right.axvspan(-12, 0, color="#f0c000", alpha=0.25, label="required 12 h window")
    right.axvline(0, color="r", lw=1, label="SAR observation 00:02:27 UTC")
    right.set_xlim(-14, 3)
    right.set_ylim(-0.7, 2.8)
    right.set_yticks([])
    right.set_xlabel("hours relative to the SAR observation")
    right.legend(fontsize=7, loc="upper right")
    right.set_title("Time coverage", fontsize=10)
    figure.text(0.01, 0.01, CREDIT, fontsize=7)
    figure.savefig(out / "forcing_coverage.png", bbox_inches="tight")
    plt.close(figure)
    print({"water": int(water.sum()), "land": int((~water).sum()),
           "recovered": int((classes == 3).sum()), "missing": int((classes == 2).sum())})


if __name__ == "__main__":
    main(Path(sys.argv[1]))
