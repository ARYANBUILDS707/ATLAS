"""Crop the small REAL Sentinel-1 test fixture from a window made by fetch_sentinel1_grd_window.py.

Output: data/sar/s1_mc20_20230924_vv_vh_384.tif (VV, VH sigma0 dB, thermal noise kept)
and its provenance. Contains modified Copernicus Sentinel data 2023.

Run from science/: uv run python ../scripts/make_real_sar_fixture.py
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window, transform

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/raw/s1_mc20_20230924_with-noise"
OUT = ROOT / "data/sar"
NAME = "s1_mc20_20230924_vv_vh_384.tif"
SIZE, ROW, COL = 384, 1000, 1000  # chosen inside the valid footprint, before any model run


def main() -> None:
    with rasterio.open(SOURCE / "sigma0_vv_vh_db.tif") as data:
        window = Window(COL, ROW, SIZE, SIZE)
        values = data.read(window=window)
        profile = data.profile | {"width": SIZE, "height": SIZE,
                                  "transform": transform(window, data.transform)}
        tags, descriptions = data.tags(), data.descriptions
    if not np.isfinite(values).all():
        raise SystemExit("the crop contains no-data")
    OUT.mkdir(parents=True, exist_ok=True)
    with rasterio.open(OUT / NAME, "w", **profile) as written:
        written.write(values)
        written.update_tags(**tags)
        for index, name in enumerate(descriptions, start=1):
            written.set_band_description(index, name)
    source = json.loads((SOURCE / "provenance.json").read_text())
    record = {k: source[k] for k in ("data_mode", "product_id", "platform", "mode",
                                     "acquired_at", "provider", "license", "thermal_noise",
                                     "units", "bands", "crs", "pixel_m")}
    record |= {"crop": {"row_off": ROW, "col_off": COL, "size": SIZE,
                        "source_raster_sha256": source["raster_sha256"]},
               "sha256": hashlib.sha256((OUT / NAME).read_bytes()).hexdigest()}
    (OUT / "s1_mc20_20230924_vv_vh_384.json").write_text(json.dumps(record, indent=1) + "\n")
    print(NAME, (OUT / NAME).stat().st_size, record["sha256"])


if __name__ == "__main__":
    main()
