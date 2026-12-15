"""Figures for the REAL MC20 case: measured AIS tracks and coverage with the SAR footprint.

AIS: measured reports (NOAA MarineCadastre), drawn as straight segments only between consecutive
reports at most 30 min apart (the approved matching gap); longer gaps are left open. No
interpolation or invented positions. Absence of reports does not show absence of vessels.

Run from backend/: uv run python ../scripts/real_mc20_figures.py OUT_DIR
"""

import csv
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import matplotlib
import numpy as np
import rasterio
from matplotlib import pyplot as plt
from rasterio.warp import transform_bounds

matplotlib.use("Agg")
ROOT = Path(__file__).resolve().parents[1]
AIS = ROOT / "data/raw/ais_mc20"
SCENE = ROOT / "data/raw/s1_mc20_20230924_with-noise"
MC20 = (-88.97, 28.94)  # approximate site position used to cut the scene
OBSERVED = datetime.fromisoformat("2023-09-24T00:02:27+00:00")
GAP_S = 30 * 60


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    tracks = defaultdict(list)
    with (AIS / "atlas_ais.csv").open() as stream:
        for row in csv.DictReader(stream):
            when = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            tracks[row["vessel_id"]].append((when.timestamp(), float(row["lon"]),
                                             float(row["lat"])))
    manifest = json.loads((AIS / "manifest.json").read_text())
    with rasterio.open(SCENE / "sigma0_vv_vh_db.tif") as data:
        west, south, east, north = transform_bounds(data.crs, "EPSG:4326", *data.bounds)

    figure, axis = plt.subplots(figsize=(10, 9), dpi=110)
    for points in tracks.values():
        points.sort()
        t, x, y = (np.array(c) for c in zip(*points, strict=True))
        breaks = np.flatnonzero(np.diff(t) > GAP_S) + 1
        for seg_x, seg_y in zip(np.split(x, breaks), np.split(y, breaks), strict=True):
            axis.plot(seg_x, seg_y, "-", lw=0.3, color="#2f6db5", alpha=0.5)
    axis.plot([west, east, east, west, west], [south, south, north, north, south], "r-", lw=1.5,
              label="Sentinel-1 window used")
    axis.plot(*MC20, "k*", ms=12, label="MC20 site (approximate)")
    box = manifest["box"]
    axis.set_xlim(box["min_lon"], box["max_lon"])
    axis.set_ylim(box["min_lat"], box["max_lat"])
    axis.set_aspect(1 / np.cos(np.radians(29)))
    axis.set_title(
        f"MEASURED AIS, NOAA MarineCadastre, {manifest['window'][0][:16]} to "
        f"{manifest['window'][1][:16]} UTC\n{manifest['rows_kept']:,} reports, "
        f"{manifest['vessels']:,} MMSIs; lines only between reports at most 30 min apart; no "
        "land mask drawn", fontsize=9)
    axis.legend(loc="lower left", fontsize=8)
    figure.text(0.01, 0.005, "Public domain (BOEM/NOAA). Missing reports do not show that no "
                "vessel was present. No vessel is implicated by this figure.", fontsize=7)
    figure.savefig(out / "ais_tracks.png", bbox_inches="tight")
    plt.close(figure)

    times = np.concatenate([np.array([p[0] for p in v]) for v in tracks.values()])
    edges = np.arange(times.min(), times.max() + 600, 600)
    counts, _ = np.histogram(times, edges)
    active = [len({v for v, pts in tracks.items() if any(a <= p[0] < b for p in pts)})
              for a, b in zip(edges[:-1:6], edges[6::6], strict=False)]
    figure, (top, bottom) = plt.subplots(2, 1, figsize=(10, 5), dpi=110, sharex=True)
    hours = (edges[:-1] - OBSERVED.timestamp()) / 3600
    top.step(hours, counts, where="post")
    top.set_ylabel("reports / 10 min")
    bottom.step((edges[:-1:6][: len(active)] - OBSERVED.timestamp()) / 3600, active, where="post")
    bottom.set_ylabel("MMSIs reporting / h")
    bottom.set_xlabel("hours relative to the SAR observation (00:02:27 UTC)")
    for axis in (top, bottom):
        axis.axvspan(-12, 0, color="#f0c000", alpha=0.15, label="12 h investigation window")
        axis.axvline(0, color="r", lw=1)
    top.legend(fontsize=8)
    top.set_title("AIS coverage inside the AIS box (MEASURED reports)", fontsize=9)
    figure.savefig(out / "ais_coverage.png", bbox_inches="tight")
    plt.close(figure)
    print({"vessels": len(tracks), "reports": int(times.size),
           "reports_per_10min": [int(counts.min()), int(counts.max())],
           "mmsi_per_hour": [min(active), max(active)]})


if __name__ == "__main__":
    main(Path(sys.argv[1]))
