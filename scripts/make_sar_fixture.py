"""Write the synthetic SAR-like raster used by browser tests. It is not SAR data.

The fixture slick outline of development case 3b6da7f53ef1 is darkened on noisy sea. It exercises
the software path only and says nothing about detection accuracy.

Run from science/: uv run python ../scripts/make_sar_fixture.py
"""

import json
from pathlib import Path

import numpy as np
import shapely
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import shape

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "data/fixtures/dev/3b6da7f53ef1/slick.geojson"
OUT = ROOT / "frontend/e2e/fixtures/3b6da7f53ef1_synthetic_sigma0_db.tif"
PIXEL_M, SIZE = 100.0, 200


def main() -> None:
    slick = shape(json.loads(SOURCE.read_text())["geometry"])
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:32642", always_xy=True)
    outline = shapely.transform(slick, to_utm.transform, interleaved=False)
    west = round(outline.centroid.x, -2) - SIZE / 2 * PIXEL_M
    north = round(outline.centroid.y, -2) + SIZE / 2 * PIXEL_M
    affine = from_origin(west, north, PIXEL_M, PIXEL_M)
    dark = rasterize([outline], out_shape=(SIZE, SIZE), transform=affine).astype(bool)
    db = -14 + np.random.default_rng(20261214).normal(0, 0.8, (SIZE, SIZE))
    db[dark] -= 8
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=SIZE, height=SIZE, count=1, dtype="float32",
                         crs="EPSG:32642", transform=affine, compress="deflate") as data:
            data.write(db.astype("float32"), 1)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_bytes(memory.read())
    print(OUT.relative_to(ROOT), OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
