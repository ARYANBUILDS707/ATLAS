"""Cut a calibrated, georeferenced VV/VH sigma0 window from one real Sentinel-1 IW GRD product.

REAL DATA. Source: Copernicus Sentinel-1 Level-1 GRD, read from the Microsoft Planetary Computer
`sentinel-1-grd` collection with an anonymous read token. Only the requested window of each COG is
fetched. Output: a GeoTIFF (band 1 VV, band 2 VH, sigma0 in dB, float32) and a provenance record.

Processing, in order, for each polarization:
1. Digital numbers from the product's own COG (radar geometry).
2. Thermal noise removal, only with `noise-removed`: DN^2 minus the annotated range noise LUT
   times the azimuth noise LUT. With `with-noise` the thermal noise floor stays in.
3. Calibration to sigma0: divided by the annotated sigmaNought LUT squared (bilinear in line and
   pixel between annotation vectors).
4. Values at or below zero after noise removal are set to no-data, never clipped to a floor.
5. Reprojection to UTM at 10 m with the product's ground control points (bilinear), then dB.

No speckle filter, no terrain flattening, no incidence-angle normalization.

Licence of the output: Contains modified Copernicus Sentinel data <year>. Copernicus Sentinel data
are free and open (Copernicus data policy, Regulation (EU) No 1159/2013).

Run from science/:
  uv run python ../scripts/fetch_sentinel1_grd_window.py PRODUCT_ID LON LAT SIZE_PX \
      {with-noise|noise-removed} OUT_DIR
"""

import hashlib
import json
import sys
import urllib.request
import xml.etree.ElementTree as ElementTree
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import rasterio
from pyproj import CRS
from rasterio.transform import GCPTransformer
from rasterio.warp import Resampling, calculate_default_transform, reproject
from rasterio.windows import Window

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-1-grd"
PIXEL_M = 10.0


def _get(url: str, data: bytes | None = None) -> bytes:
    headers = {"Content-Type": "application/json"} if data else {}
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=60) as reply:
        return reply.read()


def _item(product_id: str) -> dict:
    body = json.dumps({"collections": ["sentinel-1-grd"], "ids": [product_id]}).encode()
    features = json.loads(_get(f"{STAC}/search", body))["features"]
    if len(features) != 1:
        raise SystemExit(f"product not found: {product_id}")
    return features[0]


def _floats(text: str) -> np.ndarray:
    return np.array(text.split(), dtype=np.float64)


def _vectors(root, path: str, key: str):
    """(lines, pixels per vector, values per vector) of an annotation vector list."""
    lines, pixels, values = [], [], []
    for vector in root.iter(path):
        lines.append(int(vector.findtext("line")))
        pixels.append(_floats(vector.findtext("pixel")))
        values.append(_floats(vector.findtext(key)))
    return np.array(lines), pixels, values


def _grid(lines, pixels, values, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Bilinear: along pixel within each vector, then along line between vectors."""
    along = np.stack([np.interp(cols, p, v) for p, v in zip(pixels, values, strict=True)])
    out = np.empty((rows.size, cols.size))
    for j in range(cols.size):
        out[:, j] = np.interp(rows, lines, along[:, j])
    return out


def _azimuth_noise(root, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Azimuth noise blocks (IPF 2.9 and later); 1 where the product has none."""
    out = np.ones((rows.size, cols.size))
    for block in root.iter("noiseAzimuthVector"):
        first_line, last_line = int(block.findtext("firstAzimuthLine")), int(
            block.findtext("lastAzimuthLine"))
        first_px, last_px = int(block.findtext("firstRangeSample")), int(
            block.findtext("lastRangeSample"))
        r = (rows >= first_line) & (rows <= last_line)
        c = (cols >= first_px) & (cols <= last_px)
        if r.any() and c.any():
            lut = np.interp(rows[r], _floats(block.findtext("line")),
                            _floats(block.findtext("noiseAzimuthLut")))
            out[np.ix_(r, c)] = lut[:, None]
    return out


def _sigma0(href: str, calibration: bytes, noise: bytes, window: Window, remove_noise: bool
            ) -> np.ndarray:
    with rasterio.open(href) as data:
        dn = data.read(1, window=window).astype(np.float64)
    rows = np.arange(window.row_off, window.row_off + window.height, dtype=np.float64)
    cols = np.arange(window.col_off, window.col_off + window.width, dtype=np.float64)
    cal = ElementTree.fromstring(calibration)
    a_sigma = _grid(*_vectors(cal, "calibrationVector", "sigmaNought"), rows, cols)
    nroot = ElementTree.fromstring(noise)
    key = "noiseRangeLut" if next(nroot.iter("noiseRangeVector"), None) is not None else "noiseLut"
    path = "noiseRangeVector" if key == "noiseRangeLut" else "noiseVector"
    range_noise = _grid(*_vectors(nroot, path, key), rows, cols)
    power = dn**2 - (range_noise * _azimuth_noise(nroot, rows, cols) if remove_noise else 0.0)
    sigma0 = power / a_sigma**2
    sigma0[(dn == 0) | (power <= 0)] = np.nan
    return sigma0


def main(product_id: str, lon: float, lat: float, size: int, noise: str, out_dir: Path) -> None:
    if noise not in ("with-noise", "noise-removed"):
        raise SystemExit("noise must be with-noise or noise-removed")
    remove_noise = noise == "noise-removed"
    item = _item(product_id)
    token = json.loads(_get(TOKEN))["token"]
    signed = {k: f"{a['href']}?{token}" for k, a in item["assets"].items()}

    with rasterio.open(signed["vv"]) as data:
        gcps, gcp_crs = data.gcps
        shape = (data.height, data.width)
    row, col = GCPTransformer(gcps).rowcol(lon, lat)
    row0 = int(np.clip(row - size // 2, 0, shape[0] - size))
    col0 = int(np.clip(col - size // 2, 0, shape[1] - size))
    window = Window(col0, row0, size, size)

    bands, annotation = [], {}
    for pol in ("vv", "vh"):
        calibration = _get(signed[f"schema-calibration-{pol}"])
        noise_xml = _get(signed[f"schema-noise-{pol}"])
        annotation[pol] = {"calibration_sha256": hashlib.sha256(calibration).hexdigest(),
                           "noise_sha256": hashlib.sha256(noise_xml).hexdigest()}
        bands.append(_sigma0(signed[pol], calibration, noise_xml, window, remove_noise))

    # Window GCPs: shift to window coordinates for the warp.
    local = [rasterio.control.GroundControlPoint(g.row - row0, g.col - col0, g.x, g.y, g.z)
             for g in gcps]
    zone = int((lon + 180) // 6) + 1
    utm = CRS.from_epsg((32600 if lat >= 0 else 32700) + zone)
    transform, width, height = calculate_default_transform(
        gcp_crs, utm, size, size, gcps=local, resolution=PIXEL_M)
    out = np.full((2, height, width), np.nan, dtype=np.float32)
    for index, band in enumerate(bands):
        reproject(band.astype(np.float32), out[index], src_crs=gcp_crs, gcps=local,
                  dst_transform=transform, dst_crs=utm, resampling=Resampling.bilinear,
                  src_nodata=np.nan, dst_nodata=np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        db = np.where(np.isfinite(out) & (out > 0), 10 * np.log10(out), np.nan).astype(np.float32)

    properties = item["properties"]
    year = properties["datetime"][:4]
    licence = (f"Contains modified Copernicus Sentinel data {year}. Free and open under the "
               "Copernicus data policy (Regulation (EU) No 1159/2013).")
    out_dir.mkdir(parents=True, exist_ok=True)
    raster = out_dir / "sigma0_vv_vh_db.tif"
    with rasterio.open(raster, "w", driver="GTiff", width=width, height=height, count=2,
                       dtype="float32", crs=utm, transform=transform, nodata=np.nan,
                       compress="deflate", predictor=3) as data:
        data.write(db)
        data.set_band_description(1, "VV")
        data.set_band_description(2, "VH")
        data.update_tags(units="sigma0_db", product_id=product_id,
                         acquired_at=properties["datetime"], license=licence,
                         processing=f"{noise}; sigma0 calibration; GCP warp, 10 m")
    record = {
        "data_mode": "real",
        "product_id": product_id,
        "platform": properties.get("platform"),
        "mode": properties.get("sar:instrument_mode"),
        "product_type": properties.get("sar:product_type"),
        "polarizations": properties.get("sar:polarizations"),
        "orbit_state": properties.get("sat:orbit_state"),
        "relative_orbit": properties.get("sat:relative_orbit"),
        "acquired_at": properties["datetime"],
        "start": properties.get("start_datetime"),
        "end": properties.get("end_datetime"),
        "provider": "Copernicus Sentinel-1 (ESA), via Microsoft Planetary Computer",
        "license": licence,
        "source_assets": {k: item["assets"][k]["href"] for k in
                          ("vv", "vh", "schema-calibration-vv", "schema-calibration-vh",
                           "schema-noise-vv", "schema-noise-vh")},
        "annotation_sha256": annotation,
        "radar_window": {"row_off": row0, "col_off": col0, "size": size},
        "target_lon_lat": [lon, lat],
        "crs": utm.to_string(),
        "pixel_m": PIXEL_M,
        "shape": [height, width],
        "bands": {"1": "VV", "2": "VH"},
        "units": "sigma0_db",
        "thermal_noise": noise,
        "processing": __doc__.split("Processing, in order")[1].split("Licence")[0].strip(),
        "nodata_fraction": {p: float(np.isnan(db[i]).mean()) for i, p in enumerate(("VV", "VH"))},
        "raster_sha256": hashlib.sha256(raster.read_bytes()).hexdigest(),
        "created_at": datetime.now(UTC).isoformat(),
    }
    (out_dir / "provenance.json").write_text(json.dumps(record, indent=1) + "\n")
    print(json.dumps({k: record[k] for k in ("product_id", "acquired_at", "shape", "crs",
                                             "nodata_fraction", "raster_sha256")}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4]), sys.argv[5],
         Path(sys.argv[6]))
