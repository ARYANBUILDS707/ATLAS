"""Create the second REAL case: NOAA MPSR 2024-08-16 23:28 UTC, Atlantic off Florida (D119).

Independent documentation: NOAA NESDIS Satellite Analysis Branch, Marine Pollution Surveillance
Report 20240816_2328_SENTINEL1A_OIL (possible oil, "unconfirmed as oil", confidence High,
27 45'33"N 80 01'13"W, 1.88 km2, 5.93 NM long). NOAA's remarks about nearby vessels are an analyst's
note, not truth, and are not given to ATLAS.

Uploads, all REAL: the Sentinel-1 VV/VH window; the NOAA MarineCadastre AIS subset (split under the
upload limits, rows unchanged); the normalized ERA5 + Copernicus Marine forcing. Runs automatic
detection with the default classical detector and with the experimental pretrained model.

Never uploads or accepts a slick geometry: a candidate needs the owner's review first.

Run from backend/ with an API running:
  uv run python ../scripts/create_real_fl_case.py API_URL [EXISTING_CASE_ID]
"""

import hashlib
import json
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from create_real_mc20_case import call, parts  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCENE = ROOT / "data/raw/s1_fl_20240816/with-noise"
AIS = ROOT / "data/raw/ais_fl_20240816"
FORCING = ROOT / "data/raw/forcing_fl_20240816"
OUT = ROOT / "docs/evaluation/real_fl_20240816"


def main(api: str, existing: str | None = None) -> None:
    scene = json.loads((SCENE / "provenance.json").read_text())
    acquired = scene["acquired_at"][:19] + "Z"
    if existing:
        case = call(f"{api}/cases/{existing}")
        stored = call(f"{api}/cases/{existing}/assets")["items"]
    else:
        case = call(f"{api}/cases", "POST", json.dumps({
            "title": "REAL Sentinel-1 off Florida, NOAA MPSR 2024-08-16 23:28 UTC (possible oil, "
                     "unconfirmed)", "data_mode": "real", "observation_time": acquired,
            "horizon_hours": 12}).encode())
        stored = []
    hashes = {a["sha256"]: a for a in stored}
    print("case", case["id"], acquired)

    def upload(kind, data, media, provider, product, licence):
        digest = hashlib.sha256(data).hexdigest()
        if digest in hashes:
            return hashes[digest]
        query = urllib.parse.urlencode({"kind": kind, "data_mode": "real", "provider": provider,
                                        "product_id": product, "license": licence,
                                        "sha256": digest})
        return call(f"{api}/cases/{case['id']}/assets?{query}", "POST", data, media)

    sar = upload("sar_geotiff", (SCENE / "sigma0_vv_vh_db.tif").read_bytes(), "image/tiff",
                 scene["provider"], scene["product_id"], scene["license"])
    manifest = json.loads((AIS / "manifest.json").read_text())
    ais = []
    for index, data in enumerate(parts(AIS / "atlas_ais.csv"), start=1):
        asset = upload("ais_csv", data, "text/csv", manifest["provider"],
                       f"AIS_2024_08_16+17 subset part {index}", manifest["licence"])
        ais.append({"id": asset["id"], "sha256": asset["sha256"], "bytes": len(data)})
    forcing_manifest = json.loads((FORCING / "manifest.json").read_text())
    forcing = upload(
        "forcing_nc", (FORCING / "atlas_forcing.nc").read_bytes(), "application/x-netcdf",
        "ECMWF ERA5 (CDS) + Copernicus Marine GLOBAL_ANALYSISFORECAST_PHY_001_024",
        "atlas-normalized ERA5 u10/v10 + CMEMS uo/vo, 2024-08-16T09/2024-08-17T01",
        "ERA5: CC-BY 4.0 (Copernicus Climate Change Service); Copernicus Marine: CMEMS licence")

    detections = {}
    for detector in ("classical", "pretrained"):
        detection = call(f"{api}/cases/{case['id']}/detections", "POST", json.dumps({
            "sar_asset_id": sar["id"], "units": "sigma0_db", "water": "all_water",
            "acquired_at": acquired, "polarizations": {"vv": 1, "vh": 2},
            "detector": detector}).encode())
        while detection["state"] == "RUNNING":
            time.sleep(3)
            detection = call(f"{api}/cases/{case['id']}/detections/{detection['detection_id']}")
        result = detection.get("result") or {}
        detections[detector] = {"id": detection["detection_id"], "state": detection["state"],
                                "candidates": len(result.get("candidates", [])),
                                "error": detection.get("error_code")}
        print(detector, detections[detector])
    OUT.mkdir(parents=True, exist_ok=True)
    record = {"case_id": case["id"], "observation_time": acquired, "data_mode": "real",
              "sar_asset": sar["id"], "ais_assets": ais, "forcing_asset": forcing["id"],
              "forcing_inputs": forcing_manifest, "detections": detections,
              "slick": "none uploaded: no candidate has been reviewed and accepted by the owner"}
    (OUT / "case.json").write_text(json.dumps(record, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), sys.argv[2] if len(sys.argv) > 2 else None)
