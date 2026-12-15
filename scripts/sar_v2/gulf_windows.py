"""GulfOilSAR (Zenodo 23261453, CC BY 4.0) look-alike windows with real Sentinel-1 sigma0 (D124).

GulfOilSAR holds polygons and features only, no imagery. For selected source products this cuts a
calibrated, thermal-noise-removed VV/VH window with scripts/fetch_sentinel1_grd_window.py and
rasterizes the product's labels on it: 0 inside look-alike polygons, 1 inside oil polygons,
255 elsewhere (unlabelled: annotations are not known to be exhaustive). Band 2 holds the
look-alike polygon id.

  uv run python ../scripts/sar_v2/gulf_windows.py plan N_PRODUCTS    # freeze products + splits
  uv run python ../scripts/sar_v2/gulf_windows.py fetch              # fetch planned windows
"""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import rasterio
import shapely
import shapely.ops
from pyproj import Transformer
from rasterio.features import rasterize

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/gulfoilsar"
DOCS = ROOT / "docs/evaluation/sar_v2"
SEED = 20261215
SIZE = 1024  # 10 m pixels: about 10 km windows
FILES = {"look_alike": "training_2022_look_alike.gpkg", "oil": "training_2022_oil_spill.gpkg"}


def _geometry(blob: bytes):
    flags = blob[3]
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(flags >> 1) & 7]
    return shapely.from_wkb(blob[8 + envelope:])


def polygons(kind: str) -> list[dict]:
    path = RAW / FILES[kind]
    table = path.stem
    with sqlite3.connect(path) as db:
        rows = db.execute(f'select fid, source, geom from "{table}"').fetchall()
    return [{"fid": f, "source": s, "geom": _geometry(g)} for f, s, g in rows if s and g]


def plan(n: int) -> None:
    look = polygons("look_alike")
    products = sorted({p["source"] for p in look})
    rng = np.random.default_rng(SEED)
    chosen = [products[i] for i in rng.permutation(len(products))[:n]]
    windows = []
    for product in chosen:
        candidates = [p for p in look if p["source"] == product]
        centre = candidates[rng.integers(len(candidates))]["geom"].representative_point()
        windows.append({"name": product[17:32] + "_" + product[-4:], "product": product,
                        "lon": round(centre.x, 5), "lat": round(centre.y, 5)})
    k = len(windows)
    cut = (k // 2, k // 2 + k // 4)
    record = json.loads((DOCS / "splits.json").read_text())
    record["gulf"] = {
        "source": "GulfOilSAR training_2022 polygons (Zenodo 23261453, CC BY 4.0), Arabian/Persian Gulf",
        "rule": (f"products drawn with seed {SEED} from {len(products)} with look-alike polygons; "
                 "one window per product centred on a random look-alike polygon; split by product"),
        "frozen_at": "before any window was fetched or any model trained on it",
        "product_id_note": "GulfOilSAR ids carry a 4-character CRC suffix, removed for the Planetary Computer lookup",
        "train": {"windows": [w["name"] for w in windows[:cut[0]]]},
        "val": {"windows": [w["name"] for w in windows[cut[0]:cut[1]]]},
        "test": {"windows": [w["name"] for w in windows[cut[1]:]]},
        "plan": windows,
    }
    (DOCS / "splits.json").write_text(json.dumps(record, indent=1) + "\n")
    print(f"{len(products)} products; planned {k}:", {s: len(record['gulf'][s]['windows'])
                                                     for s in ("train", "val", "test")})


def fetch() -> None:
    plan_rows = json.loads((DOCS / "splits.json").read_text())["gulf"]["plan"]
    look, oil = polygons("look_alike"), polygons("oil")
    for w in plan_rows:
        out = RAW / "windows" / w["name"]
        raster = out / "sigma0_vv_vh_db.tif"
        if not raster.exists():
            r = subprocess.run([sys.executable, str(ROOT / "scripts/fetch_sentinel1_grd_window.py"),
                                w["product"].rsplit("_", 1)[0], str(w["lon"]), str(w["lat"]), str(SIZE),
                                "noise-removed", str(out)], capture_output=True, text=True)
            if r.returncode:
                print("FAILED", w["name"], r.stderr[-300:], flush=True)
                continue
        with rasterio.open(raster) as data:
            to_crs = Transformer.from_crs("EPSG:4326", data.crs, always_xy=True).transform
            shape, transform, profile = (data.height, data.width), data.transform, data.profile
        cls = np.full(shape, 255, dtype=np.int32)
        ids = np.zeros(shape, dtype=np.int32)
        la = [(shapely.ops.transform(to_crs, p["geom"]), p["fid"]) for p in look
              if p["source"] == w["product"]]
        oi = [(shapely.ops.transform(to_crs, p["geom"]), 1) for p in oil
              if p["source"] == w["product"]]
        if la:
            ids = rasterize(la, out_shape=shape, transform=transform, fill=0, dtype="int32")
            cls[ids > 0] = 0
        if oi:
            cls[rasterize(oi, out_shape=shape, transform=transform, fill=0, dtype="uint8") > 0] = 1
        profile.update(count=2, dtype="int32", nodata=None)
        with rasterio.open(out / "labels.tif", "w", **profile) as dst:
            dst.write(np.stack([cls, ids]))
        print(w["name"], {"look_alike_px": int((cls == 0).sum()), "oil_px": int((cls == 1).sum()),
                          "look_alike_polygons": len(np.unique(ids[ids > 0]))}, flush=True)


if __name__ == "__main__":
    plan(int(sys.argv[2])) if sys.argv[1] == "plan" else fetch()
