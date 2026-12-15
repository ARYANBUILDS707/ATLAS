"""Detection-only demo on labelled REAL SAR benchmark data (final sprint, Phase 2 fallback).

NOT a matched real-world investigation: there is no AIS, no forcing and no slick upload. It shows
automatic detection on a real Sentinel-1 tile whose oil pixels were labelled by the dataset authors,
with the published label beside the detector output.

Tile: NGA-Spill 2015_05_28/1774 (Lateef et al., Zenodo 10.5281/zenodo.20111599, CC BY 4.0). It is
from the DEVELOPMENT split (docs/evaluation/sar_experimental/splits.json), never the held-out one.
The record gives a date only; the case time is set to 00:00 UTC of that date and labelled as such.

Run from backend/ with an API running:  uv run python ../scripts/create_benchmark_demo_case.py API
"""

import hashlib
import json
import sys
import time
import urllib.parse
from pathlib import Path

import numpy as np
import rasterio
import shapely
from pyproj import Transformer
from rasterio.features import shapes
from shapely.geometry import mapping, shape

sys.path.insert(0, str(Path(__file__).parent))
from create_real_mc20_case import call  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TILE = "2015_05_28/images/1774_2015_05_28.tif"
IMAGE = ROOT / "data/raw/nga_spill" / TILE
MASK = ROOT / "data/raw/nga_spill" / TILE.replace("/images/", "/masks/")
OUT = ROOT / "docs/evaluation/benchmark_demo"


def label_geojson() -> tuple[dict, np.ndarray]:
    with rasterio.open(MASK) as data:
        oil = data.read(1) == 1
        to_wgs84 = Transformer.from_crs(data.crs, "EPSG:4326", always_xy=True)
        polygons = [shapely.transform(shape(g), to_wgs84.transform, interleaved=False)
                    for g, v in shapes(oil.astype(np.uint8), mask=oil, transform=data.transform)]
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": mapping(p),
         "properties": {"source": "NGA-Spill published label (CC BY 4.0)"}} for p in polygons]}, oil


def main(api: str) -> None:
    splits = json.loads((ROOT / "docs/evaluation/sar_experimental/splits.json").read_text())
    if [TILE, TILE.replace("/images/", "/masks/")] not in splits["development"]:
        raise SystemExit("the demo tile must come from the development split")
    case = call(f"{api}/cases", "POST", json.dumps({
        "title": "BENCHMARK DEMO, detection only: NGA-Spill labelled Sentinel-1 tile 1774, "
                 "2015-05-28 (time of day not published; no AIS or forcing; not an investigation)",
        "data_mode": "real", "observation_time": "2015-05-28T00:00:00Z",
        "horizon_hours": 12}).encode())
    data = IMAGE.read_bytes()
    query = urllib.parse.urlencode({
        "kind": "sar_geotiff", "data_mode": "real", "sha256": hashlib.sha256(data).hexdigest(),
        "provider": "NGA-Spill, Lateef et al., Zenodo 10.5281/zenodo.20111599",
        "product_id": f"NGA-Spill {TILE}",
        "license": "CC BY 4.0; contains modified Copernicus Sentinel data 2015"})
    sar = call(f"{api}/cases/{case['id']}/assets?{query}", "POST", data, "image/tiff")
    detection = call(f"{api}/cases/{case['id']}/detections", "POST", json.dumps({
        "sar_asset_id": sar["id"], "units": "sigma0_db", "water": "all_water",
        "acquired_at": "2015-05-28T00:00:00Z", "polarizations": {"vv": 1, "vh": 2},
        "detector": "classical"}).encode())
    while detection["state"] == "RUNNING":
        time.sleep(2)
        detection = call(f"{api}/cases/{case['id']}/detections/{detection['detection_id']}")
    candidates = (detection.get("result") or {}).get("candidates", [])
    label, _ = label_geojson()
    found = shapely.union_all([shape(c["geometry"]) for c in candidates]) if candidates else None
    truth = shapely.union_all([shape(f["geometry"]) for f in label["features"]])
    overlap = None if found is None else found.intersection(truth).area / found.union(truth).area
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "label.geojson").write_text(json.dumps(label))
    record = {"case_id": case["id"], "data_mode": "real benchmark (labelled), detection only",
              "tile": TILE, "split": "development", "sar_asset": sar["id"],
              "detection": {"id": detection["detection_id"], "state": detection["state"],
                            "detector": "classical atlas-sar/dark-region-1",
                            "candidates": len(candidates)},
              "candidate_label_iou_wgs84_area": overlap,
              "note": "Development tile: engineering choices were made on this split, so this is "
                      "a demonstration, not a measurement."}
    (OUT / "case.json").write_text(json.dumps(record, indent=1) + "\n")
    print(json.dumps(record, indent=1))


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"))
