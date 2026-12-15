"""Record the provenance of the real MC20 forcing and upload it to the existing real case.

Inputs (downloaded by the owner with their own accounts; no credential is read here):
data/raw/forcing_mc20/{era5_u10_v10.nc, cmems_uo_vo.nc, manifest.json} and the normalized file.
Writes docs/evaluation/real_mc20/forcing_provenance.json, then uploads the normalized file through
the API with provider, product and licence naming both sources. No new case is created.

Run from science/ or backend/:
  uv run python ../scripts/upload_real_forcing.py API_URL CASE_ID NORMALIZED.nc
"""

import hashlib
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/forcing_mc20"
OUT = ROOT / "docs/evaluation/real_mc20/forcing_provenance.json"
ERA5 = ("ECMWF ERA5 hourly data on single levels (reanalysis-era5-single-levels, "
        "10.24381/cds.adbb2d47), Copernicus Climate Change Service")
CMEMS = ("Copernicus Marine GLOBAL_ANALYSISFORECAST_PHY_001_024, dataset "
         "cmems_mod_glo_phy_anfc_0.083deg_PT1H-m version 202406 (Mercator Ocean International)")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(api: str, case_id: str, normalized: Path) -> None:
    manifest = json.loads((RAW / "manifest.json").read_text())
    era5, cmems = manifest["era5_u10_v10.nc"], manifest["cmems_uo_vo.nc"]
    for name, entry in (("era5_u10_v10.nc", era5), ("cmems_uo_vo.nc", cmems)):
        if sha(RAW / name) != entry["sha256"]:
            raise SystemExit(f"{name} no longer matches its manifest")
    record = {
        "data_mode": "real (model-derived environmental fields: reanalysis and ocean analysis)",
        "sources": {
            "era5_u10_v10.nc": {"product": ERA5, "variables": ["u10", "v10"],
                                "native": "0.25 degree, hourly", "licence": "CC-BY 4.0",
                                "credit": "Contains modified Copernicus Climate Change Service "
                                          "information 2023"} | era5,
            "cmems_uo_vo.nc": {"product": CMEMS, "variables": ["uo", "vo"],
                               "native": "1/12 degree, hourly means, depth 0.494 m",
                               "licence": "Copernicus Marine Service licence",
                               "credit": "E.U. Copernicus Marine Service Information"} | cmems,
        },
        "normalized": {
            "file": normalized.name, "sha256": sha(normalized), "bytes": normalized.stat().st_size,
            "adapter": "atlas_science.providers.forcing_from_era5_cmems",
            "transforms": [
                "u10/v10: latitude reordered to ascending",
                "surface level at 0.494 m selected",
                "currents interpolated linearly in time to the wind times on their own grid, "
                "exact at sample times (here all times coincide, so currents are unchanged)",
                "wind interpolated bilinearly from 0.25 degree to the 1/12 degree current grid",
                "land: nodes where the current product never has a value (290 of 1634)",
                "no extrapolation; no filling; Stokes drift and tides not included",
            ],
            "time_coverage_utc": ["2023-09-23T10:00:00Z", "2023-09-24T02:00:00Z"],
            "box": [-90.75, 27.416672, -87.25, 30.5],
        },
        "superseded": {
            "file": "atlas_forcing.nc", "sha256": sha(RAW / "atlas_forcing.nc"),
            "reason": "normalized before an adapter fix: 65 coastal water nodes with finite "
                      "currents were marked missing at every time (3-D interpolation spread NaN "
                      "from land). Kept for comparison, never uploaded.",
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(record, indent=1) + "\n")

    query = urllib.parse.urlencode({
        "kind": "forcing_nc", "data_mode": "real", "sha256": record["normalized"]["sha256"],
        "provider": "ECMWF/Copernicus C3S (ERA5 wind) and Mercator Ocean/Copernicus Marine "
                    "(currents); normalized by ATLAS",
        "product_id": f"ERA5 reanalysis-era5-single-levels u10,v10 sha256:{era5['sha256']}; "
                      "CMEMS cmems_mod_glo_phy_anfc_0.083deg_PT1H-m_202406 uo,vo "
                      f"sha256:{cmems['sha256']}; provenance "
                      "docs/evaluation/real_mc20/forcing_provenance.json",
        "license": "ERA5: CC-BY 4.0, contains modified Copernicus Climate Change Service "
                   "information 2023. Currents: E.U. Copernicus Marine Service Information, "
                   "Copernicus Marine Service licence.",
    })
    request = urllib.request.Request(f"{api}/cases/{case_id}/assets?{query}",
                                     normalized.read_bytes(),
                                     {"Content-Type": "application/x-netcdf"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=120) as reply:
            asset = json.loads(reply.read())
    except urllib.error.HTTPError as error:
        raise SystemExit(f"upload refused: {error.code} {error.read()[:400]!r}") from None
    print(json.dumps({"asset": asset["id"], "sha256": asset["sha256"],
                      "coverage": asset.get("coverage"), "transforms": asset.get("transforms")},
                     indent=1))


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), sys.argv[2], Path(sys.argv[3]))
