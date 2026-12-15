"""Request the matched MC20 forcing from the official providers. Needs the owner's free accounts.

Nothing here stores or prints a credential. Each client reads its own configuration file:
  ERA5 (Copernicus Climate Data Store): ~/.cdsapirc, written by the owner (see
      docs/REAL_DATA_INTEGRATION.md); the ERA5 licence must be accepted on the dataset page.
  Currents (Copernicus Marine): `copernicusmarine login`, run once by the owner.

Requests (fixed before any data was seen):
  ERA5 reanalysis-era5-single-levels, u10 and v10, hourly, 2023-09-23 10:00 to 2023-09-24 02:00
  UTC, area N 30.75 W -91.0 S 27.0 E -87.0 (0.25 degree native grid), NetCDF.
  Copernicus Marine GLOBAL_ANALYSISFORECAST_PHY_001_024, dataset
  cmems_mod_glo_phy_anfc_0.083deg_PT1H-m version 202406 (hourly means, surface 0.494 m), uo and
  vo, same times, lon -90.75 to -87.25, lat 27.40 to 30.50, depth 0-1 m.

Run from science/ (tools are fetched for this run only; they are not project dependencies):
  uv run --with cdsapi python ../scripts/fetch_matched_forcing.py era5 ../data/raw/forcing_mc20
  uv run --with copernicusmarine python ../scripts/fetch_matched_forcing.py cmems \\
      ../data/raw/forcing_mc20
Then: uv run python ../scripts/normalize_provider_data.py forcing \\
      ../data/raw/forcing_mc20/era5_u10_v10.nc ../data/raw/forcing_mc20/cmems_uo_vo.nc \\
      ../data/raw/forcing_mc20/atlas_forcing.nc
"""

import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

START, END = "2023-09-23T10:00:00", "2023-09-24T02:00:00"
ERA5 = {
    "product_type": ["reanalysis"],
    "variable": ["10m_u_component_of_wind", "10m_v_component_of_wind"],
    "year": ["2023"], "month": ["09"], "day": ["23", "24"],
    "time": [f"{h:02d}:00" for h in range(24)],
    "area": [30.75, -91.0, 27.0, -87.0],
    "data_format": "netcdf", "download_format": "unarchived",
}
CMEMS = {
    "dataset_id": "cmems_mod_glo_phy_anfc_0.083deg_PT1H-m", "dataset_version": "202406",
    "variables": ["uo", "vo"],
    "minimum_longitude": -90.75, "maximum_longitude": -87.25,
    "minimum_latitude": 27.40, "maximum_latitude": 30.50,
    "minimum_depth": 0.0, "maximum_depth": 1.0,
    "start_datetime": START, "end_datetime": END,
}


def record(path: Path, request: dict, product: str) -> None:
    manifest = path.parent / "manifest.json"
    entries = json.loads(manifest.read_text()) if manifest.is_file() else {}
    entries[path.name] = {
        "product": product, "request": request, "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "retrieved_at": datetime.now(UTC).isoformat(), "data_mode": "real",
    }
    manifest.write_text(json.dumps(entries, indent=1) + "\n")
    print(path, entries[path.name]["bytes"], entries[path.name]["sha256"])


# Second real case (final sprint, D119): NOAA MPSR 2024-08-16 23:28 UTC off Florida.
FL_START, FL_END = "2024-08-16T09:00:00", "2024-08-17T01:00:00"
CASES = {
    "mc20": (ERA5, CMEMS),
    "fl20240816": (
        ERA5 | {"year": ["2024"], "month": ["08"], "day": ["16", "17"],
                "area": [29.5, -81.75, 26.0, -78.25]},
        CMEMS | {"minimum_longitude": -81.75, "maximum_longitude": -78.25,
                 "minimum_latitude": 26.0, "maximum_latitude": 29.5,
                 "start_datetime": FL_START, "end_datetime": FL_END},
    ),
    # High Island 536 screening case (D126): S1A 2023-07-12 00:18 UTC, NOAA IncidentNews 10632.
    "hi20230712": (
        ERA5 | {"year": ["2023"], "month": ["07"], "day": ["10", "11", "12"],
                "area": [29.5, -96.0, 26.5, -93.0]},
        CMEMS | {"minimum_longitude": -96.0, "maximum_longitude": -93.0,
                 "minimum_latitude": 26.5, "maximum_latitude": 29.5,
                 "start_datetime": "2023-07-10T00:00:00", "end_datetime": "2023-07-12T23:00:00"},
    ),
}


def main(which: str, out: Path, case: str = "mc20") -> None:
    ERA5, CMEMS = CASES[case]  # noqa: N806
    out.mkdir(parents=True, exist_ok=True)
    if which == "era5":
        import cdsapi

        target = out / "era5_u10_v10.nc"
        # Whole days are requested (the CDS form works in days); the adapter keeps only the
        # times that the current product also covers.
        cdsapi.Client().retrieve("reanalysis-era5-single-levels", ERA5, str(target))
        record(target, ERA5, "ERA5 hourly single levels (10.24381/cds.adbb2d47), CC-BY 4.0")
    elif which == "cmems":
        import copernicusmarine

        target = out / "cmems_uo_vo.nc"
        copernicusmarine.subset(**CMEMS, output_directory=str(out),
                                output_filename=target.name)
        record(target, CMEMS, "Copernicus Marine GLOBAL_ANALYSISFORECAST_PHY_001_024")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), *sys.argv[3:4])
