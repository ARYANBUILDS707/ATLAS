"""Prepare a REAL case for owner review: High Island 536, Sentinel-1A 2023-07-12 00:18 UTC (D126).

Independent documentation: NOAA IncidentNews 10632 ("Satellite Reports Detect Mystery Sheen in
High Island Area 536, offshore Texas"), three NESDIS Marine Pollution Surveillance Reports,
approx 28 02.98' N, 94 26.28' W. The documented location is used only to screen candidates.

Uploads, all REAL: the Sentinel-1 VV/VH window (noise retained) and the normalized ERA5 +
Copernicus Marine forcing. Runs the default classical detector, classical x1 and the experimental
physics-aware detector. AIS is NOT uploaded: the two MarineCadastre daily archives (about 820 MB)
exceed the agreed download budget and need the owner's approval. No slick geometry is uploaded or
accepted: every candidate needs the owner's review first.

Run from backend/ with an API running:
  uv run python ../scripts/create_real_hi_case.py API_URL
"""

import hashlib
import json
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from create_real_mc20_case import call  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCENE = ROOT / "data/raw/s1_hi20230712/with-noise"
FORCING = ROOT / "data/raw/forcing_hi20230712"
OUT = ROOT / "docs/evaluation/real_hi20230712"


def main(api: str) -> None:
    scene = json.loads((SCENE / "provenance.json").read_text())
    acquired = scene["acquired_at"][:19] + "Z"
    case = call(f"{api}/cases", "POST", json.dumps({
        "title": "REAL Sentinel-1 High Island 536, 2023-07-12 00:18 UTC (NOAA mystery sheen; "
                 "candidate unreviewed)", "data_mode": "real", "observation_time": acquired,
        "horizon_hours": 12}).encode())
    print("case", case["id"], acquired)

    def upload(kind, data, media, provider, product, licence):
        query = urllib.parse.urlencode({"kind": kind, "data_mode": "real", "provider": provider,
                                        "product_id": product, "license": licence,
                                        "sha256": hashlib.sha256(data).hexdigest()})
        return call(f"{api}/cases/{case['id']}/assets?{query}", "POST", data, media)

    sar = upload("sar_geotiff", (SCENE / "sigma0_vv_vh_db.tif").read_bytes(), "image/tiff",
                 scene["provider"], scene["product_id"], scene["license"])
    forcing = upload(
        "forcing_nc", (FORCING / "atlas_forcing.nc").read_bytes(), "application/x-netcdf",
        "ECMWF ERA5 (CDS) + Copernicus Marine GLOBAL_ANALYSISFORECAST_PHY_001_024",
        "atlas-normalized ERA5 u10/v10 + CMEMS uo/vo, 2023-07-10/2023-07-12",
        "ERA5: CC-BY 4.0 (Copernicus Climate Change Service); Copernicus Marine: CMEMS licence")
    detections = {}
    for detector in ("classical", "classical_x1", "physics"):
        detection = call(f"{api}/cases/{case['id']}/detections", "POST", json.dumps({
            "sar_asset_id": sar["id"], "units": "sigma0_db", "water": "all_water",
            "acquired_at": acquired, "polarizations": {"vv": 1, "vh": 2},
            "detector": detector}).encode())
        while detection["state"] == "RUNNING":
            time.sleep(3)
            detection = call(f"{api}/cases/{case['id']}/detections/{detection['detection_id']}")
        result = detection.get("result") or {}
        detections[detector] = {"id": detection["detection_id"], "state": detection["state"],
                                "method_id": result.get("method_id"),
                                "candidates": len(result.get("candidates", [])),
                                "error": detection.get("error_code")}
        if detector == "physics" and result:
            inf = result["detector"]["inference"]
            detections[detector]["tiers"] = [q["tier"] for q in inf["candidate_quality"]]
            detections[detector]["suitability"] = inf["observation_suitability"]["scene_class"]
        print(detector, detections[detector])
    OUT.mkdir(parents=True, exist_ok=True)
    record = {
        "case_id": case["id"], "observation_time": acquired, "data_mode": "real",
        "documentation": "https://incidentnews.noaa.gov/incident/10632",
        "sar_asset": sar["id"], "sar_product": scene["product_id"],
        "sar_sha256": scene["raster_sha256"], "forcing_asset": forcing["id"],
        "forcing_inputs": json.loads((FORCING / "manifest.json").read_text()),
        "detections": detections,
        "ais": "NOT UPLOADED: MarineCadastre AIS_2023_07_11 and AIS_2023_07_12 (about 410 MB each) "
               "exceed the remaining download budget; owner approval needed",
        "slick": "none uploaded: no candidate has been reviewed and accepted by the owner",
        "api_note": "uploaded rasters carry no NESZ band, so the API physics run reports "
                    "reliability as not assessed; the noise-aware screening is in "
                    "docs/evaluation/sar_physics/real_hi20230712/"}
    (OUT / "case.json").write_text(json.dumps(record, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"))
