"""Derived Garcia-INPE tiles with explicit no-data (D124).

The 16-BIT GeoTIFFs (float32 VV sigma0 dB) declare no no-data value, but 20 of 173 tiles contain
exact 0.0 fill outside the SNAP-processed swath (up to 74% of a tile). An exact 0.0 dB float is
taken as fill: it is written as NaN with nodata=NaN. Values are otherwise unchanged.

  uv run python ../scripts/sar_v2/garcia_nodata.py ../data/raw/garcia
"""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import rasterio

root = Path(sys.argv[1])
out = root / "derived_nodata"
out.mkdir(exist_ok=True)
record = {}
for path in sorted((root / "RASTER/IMG-TIFF/16-BIT").glob("*.tiff")):
    with rasterio.open(path) as data:
        db, profile = data.read(1), data.profile
    fill = db == 0.0
    profile.update(nodata=np.nan, compress="deflate")
    target = out / f"{path.stem}.tif"
    with rasterio.open(target, "w", **profile) as dst:
        dst.write(np.where(fill, np.nan, db).astype(np.float32), 1)
    record[path.stem] = {"fill_fraction": round(float(fill.mean()), 5),
                         "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
(out / "manifest.json").write_text(json.dumps({"rule": "exact 0.0 dB -> NaN no-data",
                                               "tiles": record}, indent=1))
print(len(record), "tiles;", sum(v["fill_fraction"] > 0 for v in record.values()), "with fill")
