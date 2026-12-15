"""Create the REAL MC20 case through the ATLAS API with matched real inputs only.

MC20 (Taylor Energy site, Gulf of Mexico) is a non-vessel-source context: a long-running release
from a damaged platform. It is not a known vessel-caused release.

What this does: creates a `real` case at the Sentinel-1 acquisition time; uploads the real
Sentinel-1 window with its provenance; uploads the normalized NOAA AIS subset, split by time into
parts under the 20 MB upload limit (rows unchanged); runs the default classical SAR detection.

What it never does: upload or accept a slick geometry. The observation polygon must come from the
owner's review of a detection candidate or a manual annotation (recorded as such), and only the
owner accepts it. Forcing is uploaded separately once ERA5 and Copernicus Marine files exist.

Run from backend/ with an API running:
  uv run python ../scripts/create_real_mc20_case.py API_URL [EXISTING_CASE_ID]
With a case ID, a case created by an interrupted run is completed: nothing already stored is sent
again.
"""

import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENE = ROOT / "data/raw/s1_mc20_20230924_with-noise"
AIS = ROOT / "data/raw/ais_mc20"
LIMIT = 19_000_000  # bytes per AIS part, below the API's 20 MB upload limit
MAX_ROWS = 190_000  # rows per AIS part, below the intake limit of 200,000


def call(url: str, method: str = "GET", body: bytes | None = None,
         content_type: str = "application/json") -> dict:
    request = urllib.request.Request(url, body, {"Content-Type": content_type}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=600) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{method} {url}: {error.code} {error.read()[:500]!r}") from None


def parts(csv_path: Path) -> list[bytes]:
    """Split by time (rows are in time order per source file), header on each part."""
    lines = csv_path.read_bytes().splitlines(keepends=True)
    header, rows = lines[0], sorted(lines[1:], key=lambda r: r.split(b",")[1])
    out, current = [], [header]
    size = len(header)
    for row in rows:
        if size + len(row) > LIMIT or len(current) > MAX_ROWS:
            out.append(b"".join(current))
            current, size = [header], len(header)
        current.append(row)
        size += len(row)
    out.append(b"".join(current))
    return out


def main(api: str, existing: str | None = None) -> None:
    scene = json.loads((SCENE / "provenance.json").read_text())
    acquired = scene["acquired_at"][:19] + "Z"  # whole seconds: the case API takes them
    if existing:
        case = call(f"{api}/cases/{existing}")
        stored = call(f"{api}/cases/{existing}/assets")["items"]
    else:
        case = call(f"{api}/cases", "POST", json.dumps({
            "title": "REAL Sentinel-1 MC20 (Taylor Energy site, non-vessel source context), "
                     "2023-09-24", "data_mode": "real", "observation_time": acquired,
            "horizon_hours": 12}).encode())
        stored = []
    hashes = {a["sha256"]: a for a in stored}
    print("case", case["id"], acquired)

    def upload(kind: str, data: bytes, media: str, provider: str, product: str, licence: str):
        query = urllib.parse.urlencode({"kind": kind, "data_mode": "real", "provider": provider,
                                        "product_id": product, "license": licence,
                                        "sha256": hashlib.sha256(data).hexdigest()})
        digest = hashlib.sha256(data).hexdigest()
        if digest in hashes:
            return hashes[digest]
        return call(f"{api}/cases/{case['id']}/assets?{query}", "POST", data, media)

    raster = (SCENE / "sigma0_vv_vh_db.tif").read_bytes()
    sar = upload("sar_geotiff", raster, "image/tiff", scene["provider"], scene["product_id"],
                 scene["license"])
    print("sar", sar["id"], sar["sha256"])

    manifest = json.loads((AIS / "manifest.json").read_text())
    uploaded = []
    for index, data in enumerate(parts(AIS / "atlas_ais.csv"), start=1):
        asset = upload("ais_csv", data, "text/csv", manifest["provider"],
                       f"AIS_2023_09_23+24 subset part {index}", manifest["licence"])
        uploaded.append({"id": asset["id"], "sha256": asset["sha256"], "bytes": len(data)})
        print("ais part", index, len(data), asset["sha256"][:12])

    detection = call(f"{api}/cases/{case['id']}/detections", "POST", json.dumps({
        "sar_asset_id": sar["id"], "units": "sigma0_db", "water": "all_water",
        "acquired_at": acquired, "polarizations": {"vv": 1, "vh": 2}}).encode())
    while detection["state"] == "RUNNING":
        time.sleep(2)
        detection = call(f"{api}/cases/{case['id']}/detections/{detection['detection_id']}")
    result = detection.get("result") or {}
    record = {"case_id": case["id"], "observation_time": acquired, "sar_asset": sar["id"],
              "ais_assets": uploaded, "detection": {
                  "id": detection["detection_id"], "state": detection["state"],
                  "detector": (result.get("detector") or {}).get("kind"),
                  "candidates": len(result.get("candidates", [])),
                  "error": detection.get("error_code")},
              "slick": "none uploaded: awaiting owner annotation or candidate review",
              "forcing": "none: ERA5 and Copernicus Marine need the owner's accounts"}
    (ROOT / "docs/evaluation/real_mc20/case.json").write_text(json.dumps(record, indent=1) + "\n")
    print(json.dumps(record["detection"]))


if __name__ == "__main__":
    import urllib.parse

    main(sys.argv[1].rstrip("/"), sys.argv[2] if len(sys.argv) > 2 else None)
