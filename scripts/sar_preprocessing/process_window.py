"""Re-process an existing ATLAS Sentinel-1 window with `atlas-s1-grd/2` (D125). REAL DATA.

Reads the same radar-geometry DN window as an existing provenance record (only that window of each
COG plus the annotation XMLs; never the full product) and writes, on one UTM 10 m grid:
- A_with-noise.tif, B_nr-nan.tif: sigma0 dB (VV, VH); B reproduces the original adapter;
- C_nr-snap-clip_linear.tif: sigma0 LINEAR (VV, VH), SNAP-compatible noise removal and clip floor
  (linear because clipped pixels fall below the -100 dB plausibility limit of the dB reader);
- status.tif: per-polarization status (s1_radiometry codes), nearest-neighbour;
- aux.tif: incidence angle (deg), NESZ VV and VH (dB, noise power / A^2).
Plus comparison.json: status fractions in radar geometry, noise-grid and sigma0 discrepancies
(B vs C) by polarization, incidence angle and distance to the footprint edge, and the check that
B equals the existing raster.

  uv run python ../scripts/sar_preprocessing/process_window.py EXISTING_DIR OUT_DIR
"""

import hashlib
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import rasterio
from rasterio.control import GroundControlPoint
from rasterio.warp import Resampling, calculate_default_transform, reproject
from rasterio.windows import Window
from scipy import ndimage

from atlas_science import s1_radiometry as rad

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-1-grd"


def get(url, data=None):
    headers = {"Content-Type": "application/json"} if data else {}
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=120) as r:
        return r.read()


def warp(bands, gcps, crs, dst, resampling, nodata):
    out = np.full((len(bands), dst["height"], dst["width"]), nodata, dtype=bands[0].dtype)
    for i, b in enumerate(bands):
        reproject(b, out[i], src_crs=crs, gcps=gcps, dst_transform=dst["transform"],
                  dst_crs=dst["crs"], resampling=resampling, src_nodata=nodata, dst_nodata=nodata)
    return out


def write(path, arr, dst, desc, tags):
    with rasterio.open(path, "w", driver="GTiff", width=dst["width"], height=dst["height"],
                       count=arr.shape[0], dtype=arr.dtype, crs=dst["crs"],
                       transform=dst["transform"],
                       nodata=np.nan if arr.dtype.kind == "f" else 255,
                       compress="deflate") as f:
        f.write(arr)
        for i, d in enumerate(desc, 1):
            f.set_band_description(i, d)
        f.update_tags(**tags)


def incidence_grid(ann: bytes, rows, cols):
    root = ElementTree.fromstring(ann)
    pts = [(int(p.findtext("line")), int(p.findtext("pixel")), float(p.findtext("incidenceAngle")))
           for p in root.iter("geolocationGridPoint")]
    lines = np.array(sorted({p[0] for p in pts}))
    pix = np.array(sorted({p[1] for p in pts}))
    grid = np.full((lines.size, pix.size), np.nan)
    li, pi = {v: i for i, v in enumerate(lines)}, {v: i for i, v in enumerate(pix)}
    for l_, p_, v in pts:
        grid[li[l_], pi[p_]] = v
    along = np.stack([np.interp(cols, pix, g) for g in grid])
    return np.stack([np.interp(rows, lines, along[:, j]) for j in range(cols.size)], axis=1)


def binned(values, keys, edges):
    out = {}
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        sel = (keys >= lo) & (keys < hi) & np.isfinite(values)
        if sel.sum() > 100:
            v = values[sel]
            out[f"{lo:g}-{hi:g}"] = {"n": int(sel.sum()), "median": round(float(np.median(v)), 4),
                                     "p99_abs": round(float(np.percentile(np.abs(v), 99)), 4)}
    return out


def main(existing: Path, out: Path):
    prov = json.loads((existing / "provenance.json").read_text())
    pid, win = prov["product_id"], prov["radar_window"]
    item = json.loads(get(f"{STAC}/search", json.dumps(
        {"collections": ["sentinel-1-grd"], "ids": [pid]}).encode()))["features"][0]
    token = json.loads(get(TOKEN))["token"]
    href = {k: f"{a['href']}?{token}" for k, a in item["assets"].items()}
    base = item["assets"]["vv"]["href"].rsplit("/measurement/", 1)[0]
    window = Window(win["col_off"], win["row_off"], win["size"], win["size"])
    rows = np.arange(win["row_off"], win["row_off"] + win["size"], dtype=np.float64)
    cols = np.arange(win["col_off"], win["col_off"] + win["size"], dtype=np.float64)

    radar, report, hashes = {}, {"product_id": pid, "radar_window": win}, {}
    for pol in ("vv", "vh"):
        with rasterio.open(href[pol]) as data:
            dn = data.read(1, window=window)
            gcps, gcp_crs = data.gcps
        cal = get(href[f"schema-calibration-{pol}"])
        noi = get(href[f"schema-noise-{pol}"])
        ann = get(f"{base}/annotation/iw-{pol}.xml?{token}")
        hashes[pol] = {k: hashlib.sha256(v).hexdigest() for k, v in
                       (("dn_window", dn.tobytes()), ("calibration", cal), ("noise", noi),
                        ("annotation", ann))}
        root = ElementTree.fromstring(ann)
        info = next(root.iter("imageInformation"))
        t0 = datetime.fromisoformat(info.findtext("productFirstLineUtcTime")).timestamp()
        dt = float(info.findtext("azimuthTimeInterval"))
        report.setdefault("annotation", {})[pol] = {
            "thermalNoiseCorrectionPerformed": next(root.iter("thermalNoiseCorrectionPerformed")).text,
            "ipf_note": "border noise is removed in processing from IPF 2.90"}
        a = rad.calibration_grid(cal, rows, cols)
        n_legacy = rad.noise_grid_legacy(noi, rows, cols)
        n_snap, covered = rad.noise_grid_snap(noi, rows, cols, t0, dt)
        status = rad.classify(dn, n_snap, covered)
        inc = incidence_grid(ann, rows, cols)
        measured = dn != 0
        dist = ndimage.distance_transform_edt(measured)  # px to the nearest unmeasured pixel
        noise_db = 10 * np.log10(np.where(covered & (n_snap > 0) & (n_legacy > 0),
                                          n_legacy / np.where(n_snap > 0, n_snap, 1), np.nan))
        sig = {m: rad.sigma0(dn, a, n_snap if m == "nr-snap-clip" else n_legacy, m, covered)
               for m in ("with-noise", "nr-nan", "nr-snap-clip")}
        with np.errstate(divide="ignore", invalid="ignore"):
            both = np.isfinite(sig["nr-nan"]) & np.isfinite(sig["nr-snap-clip"]) & measured
            ratio = np.where(both, 10 * np.log10(sig["nr-nan"] / sig["nr-snap-clip"]), np.nan)
        legacy_status = rad.classify(dn, n_legacy, np.ones_like(covered))
        report.setdefault("radar_geometry", {})[pol] = {
            "status_fractions": rad.status_fractions(status),
            "nesz_db_median": round(float(np.median(10 * np.log10(
                n_snap[covered & measured] / a[covered & measured] ** 2))), 3),
            "noise_grid_legacy_minus_snap_db": {
                "all": binned(noise_db, np.zeros_like(noise_db), np.array([-1.0, 1.0]))["-1-1"],
                "by_incidence_deg": binned(noise_db, inc, np.arange(29, 48, 3.0)),
                "by_distance_to_footprint_px": binned(noise_db, dist,
                                                      np.array([0, 10, 50, 200, 1e9]))},
            "sigma0_B_minus_C_db_where_both_finite": binned(ratio, np.zeros_like(ratio),
                                                            np.array([-1.0, 1.0]))["-1-1"],
            "status_changed_by_legacy_noise_grid": round(float(
                ((legacy_status == rad.NOISE_FLOOR) != (status == rad.NOISE_FLOOR))[measured].mean()), 6),
            "noise_floor_fraction_by_incidence_deg": {
                f"{lo:g}-{lo + 3:g}": round(float((status[(inc >= lo) & (inc < lo + 3) & measured]
                                                   == rad.NOISE_FLOOR).mean()), 4)
                for lo in np.arange(29, 46, 3.0) if ((inc >= lo) & (inc < lo + 3) & measured).sum() > 100},
        }
        radar[pol] = {"sig": sig, "status": status, "inc": inc,
                      "nesz": np.where(covered & measured, n_snap / a ** 2, np.nan)}

    local = [GroundControlPoint(g.row - win["row_off"], g.col - win["col_off"], g.x, g.y, g.z)
             for g in gcps]
    with rasterio.open(existing / "sigma0_vv_vh_db.tif") as ex:
        dst = {"crs": ex.crs, "transform": ex.transform, "width": ex.width, "height": ex.height}
        existing_db = ex.read()
    out.mkdir(parents=True, exist_ok=True)
    tags = {"product_id": pid, "method_id": rad.METHOD_ID,
            "licence": f"Contains modified Copernicus Sentinel data {prov['acquired_at'][:4]}"}
    lin = {}
    for m in ("with-noise", "nr-nan", "nr-snap-clip"):
        lin[m] = warp([radar[p]["sig"][m].astype(np.float32) for p in ("vv", "vh")], local,
                      gcp_crs, dst, Resampling.bilinear, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        db = {m: np.where(np.isfinite(v) & (v > 0), 10 * np.log10(v), np.nan).astype(np.float32)
              for m, v in lin.items()}
    same = {m: {p: float(np.nanmax(np.abs(db[m][i] - existing_db[i])))
                if np.isfinite(db[m][i]).any() else None for i, p in enumerate(("vv", "vh"))}
            for m in ("with-noise", "nr-nan")}
    write(out / "A_with-noise.tif", db["with-noise"], dst, ["VV", "VH"],
          tags | {"units": "sigma0_db", "method": "with-noise"})
    write(out / "B_nr-nan.tif", db["nr-nan"], dst, ["VV", "VH"],
          tags | {"units": "sigma0_db", "method": "nr-nan (original adapter)"})
    write(out / "C_nr-snap-clip_linear.tif", lin["nr-snap-clip"], dst, ["VV", "VH"],
          tags | {"units": "sigma0_linear", "method": "nr-snap-clip (SNAP clip floor 1e-5 DN^2)"})
    status = warp([radar[p]["status"] for p in ("vv", "vh")], local, gcp_crs, dst,
                  Resampling.nearest, 255)
    write(out / "status.tif", status, dst, ["VV_status", "VH_status"],
          tags | {"codes": json.dumps(rad.STATUS_NAMES)})
    aux = warp([radar["vv"]["inc"].astype(np.float32),
                (10 * np.log10(radar["vv"]["nesz"])).astype(np.float32),
                (10 * np.log10(radar["vh"]["nesz"])).astype(np.float32)], local, gcp_crs, dst,
               Resampling.bilinear, np.nan)
    write(out / "aux.tif", aux, dst, ["incidence_deg", "NESZ_VV_dB", "NESZ_VH_dB"], tags)
    report["reproduces_existing_raster_max_abs_db"] = {
        "A_vs_existing_with-noise" if "with-noise" in existing.name else "A_vs_existing": same["with-noise"],
        "B_vs_existing": same["nr-nan"]}
    report["input_sha256"] = hashes
    report["outputs_sha256"] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                                for f in sorted(out.glob("*.tif"))}
    (out / "comparison.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k: report[k] for k in ("radar_geometry", "reproduces_existing_raster_max_abs_db")},
                     indent=1)[:6000])


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
