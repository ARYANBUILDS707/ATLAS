"""Provider adapters, on small files built here to mimic provider layouts. No real product is used."""

from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from atlas_science.ais import parse_ais_csv
from atlas_science.forcing import ForcingError, NetcdfForcingProvider, summarize
from atlas_science.providers import ais_from_marine_cadastre, forcing_from_era5_cmems

START = np.datetime64("2026-01-01T00:00:00", "ns")
HOUR = np.timedelta64(1, "h")


def netcdf4(dataset, tmp_path, name):
    path = tmp_path / name
    dataset.to_netcdf(path, engine="netcdf4")
    return path.read_bytes()


def era5(tmp_path, lats=(16.0, 14.0, 12.0, 10.0), hours=13, units="m s**-1"):
    """Descending latitude and `valid_time`, as the CDS delivers. u10 equals the latitude / 10."""
    times = START + HOUR * np.arange(hours)
    lons = np.array([66.0, 68.0, 70.0, 72.0])
    u = np.broadcast_to(np.array(lats)[None, :, None] / 10, (hours, len(lats), len(lons)))
    return netcdf4(xr.Dataset(
        {name: (("valid_time", "latitude", "longitude"), np.asarray(u, "float32"),
                {"units": units}) for name in ("u10", "v10")},
        coords={"valid_time": times, "latitude": list(lats), "longitude": lons},
    ), tmp_path, "era5.nc")


def cmems(tmp_path, step_hours=3, depth=0.494, land=(0, 0)):
    times = START + HOUR * np.arange(0, 13, step_hours)
    lats, lons = np.array([11.0, 12.0, 13.0]), np.array([67.0, 68.0, 69.0])
    u = np.broadcast_to(np.arange(len(times))[:, None, None, None] * 0.1,
                        (len(times), 1, 3, 3)).copy()
    u[:, :, land[0], land[1]] = np.nan  # land
    return netcdf4(xr.Dataset(
        {name: (("time", "depth", "latitude", "longitude"), u.astype("float32"),
                {"units": "m s-1"}) for name in ("uo", "vo")},
        coords={"time": times, "depth": [depth], "latitude": lats, "longitude": lons},
    ), tmp_path, "cmems.nc")


def test_era5_and_copernicus_marine_become_a_valid_forcing_file(tmp_path):
    result = forcing_from_era5_cmems(era5(tmp_path), cmems(tmp_path))
    field = NetcdfForcingProvider(result.content).field

    summary = summarize(field)
    assert (summary.native_cadence_s, summary.surface_depth_m) == (3600, pytest.approx(0.494))
    assert summary.includes_stokes_drift is False
    assert list(field.lats) == [11.0, 12.0, 13.0]
    assert not field.water_mask[0, 0] and field.water_mask[1, 1]
    # Wind is bilinear in latitude; currents are linear in time between the 3 h fields.
    assert field.u_wind[0, :, 1] == pytest.approx([1.1, 1.2, 1.3])
    assert field.u_current[1, 1, 1] == pytest.approx(0.1 / 3, rel=1e-5)
    assert np.isnan(field.u_current[:, 0, 0]).all()
    assert any("no extrapolation" in note for note in result.transforms)
    assert any("latitude reordered" in note for note in result.transforms)


def test_water_beside_land_keeps_its_current_values(tmp_path):
    # Found on the real MC20 files: 65 coastal water nodes with finite currents became invalid.
    # The current grid is the target grid, so only time interpolation applies to currents.
    result = forcing_from_era5_cmems(era5(tmp_path), cmems(tmp_path, land=(1, 1)))
    field = NetcdfForcingProvider(result.content).field
    water = np.ones((3, 3), bool)
    water[1, 1] = False
    assert np.array_equal(field.water_mask, water)
    assert field.valid_mask[:, water].all() and not field.valid_mask[:, 1, 1].any()
    assert field.u_current[0, 0, 0] == 0  # an exact sample keeps its value
    assert field.u_current[3, 0, 0] == pytest.approx(0.1, rel=1e-6)  # on the 3 h sample
    assert field.u_current[1, 2, 2] == pytest.approx(0.1 / 3, rel=1e-5)  # between samples


@pytest.mark.parametrize(
    ("wind", "current", "reason"),
    [
        ({"lats": (12.5, 12.0)}, {}, "spatial_coverage"),
        ({}, {"step_hours": 12}, "cadence_too_coarse"),
        ({}, {"depth": 5.0}, "invalid_surface_layer"),
        ({"units": "knots"}, {}, "invalid_units"),
    ],
)
def test_unsuitable_provider_files_are_refused(tmp_path, wind, current, reason):
    with pytest.raises(ForcingError) as error:
        forcing_from_era5_cmems(era5(tmp_path, **wind), cmems(tmp_path, **current))
    assert error.value.reason == reason


def test_marine_cadastre_rows_parse_with_the_ais_contract():
    raw = (b"MMSI,BaseDateTime,LAT,LON,SOG,COG,Heading\n"
           b"367000001,2026-01-01T00:00:05,29.1,-90.2,11.5,210.0,211\n")
    result = ais_from_marine_cadastre(raw, "marinecadastre/test")
    parsed = parse_ais_csv(result.content)
    [row] = parsed.rows
    assert (row.vessel_id, row.lon, row.lat, row.sog_knots) == ("367000001", -90.2, 29.1, 11.5)
    assert row.observed_at.isoformat() == "2026-01-01T00:00:05+00:00"
    with pytest.raises(ValueError, match="BaseDateTime"):
        ais_from_marine_cadastre(b"MMSI,LAT,LON\n1,2,3\n", "x")


# REAL provider file: an excerpt of NOAA MarineCadastre AIS, 2023-09-23 (public domain).

REAL_AIS = Path(__file__).resolve().parents[2] / "data/ais/marinecadastre_2023-09-23_mc20_excerpt.csv"


def test_real_marine_cadastre_file_keeps_identity_time_position_and_motion():
    import csv
    import hashlib
    import json
    from datetime import UTC, datetime

    record = json.loads(REAL_AIS.with_suffix(".json").read_text())
    content = REAL_AIS.read_bytes()
    assert hashlib.sha256(content).hexdigest() == record["sha256"] and record["data_mode"] == "real"
    source = list(csv.DictReader(content.decode().splitlines()))
    normalized = ais_from_marine_cadastre(content, "noaa-test")
    parsed = parse_ais_csv(normalized.content)
    assert len(parsed.rows) == len(source) == record["rows"] and not parsed.rejected

    for raw, row in zip(source, parsed.rows, strict=True):
        assert row.vessel_id == raw["MMSI"] and isinstance(row.vessel_id, str)
        # BaseDateTime is UTC by the provider's convention; the instant is unchanged.
        assert row.observed_at == datetime.fromisoformat(raw["BaseDateTime"]).replace(tzinfo=UTC)
        assert (row.lon, row.lat) == (float(raw["LON"]), float(raw["LAT"]))
        assert -180 <= row.lon <= 180 and -90 <= row.lat <= 90
        assert row.source_id == "noaa-test"
        if raw["COG"] == "360.0":  # AIS code for "not available": never used as a course
            assert row.cog_degrees is None  # the original file keeps the code as written
        else:
            assert row.cog_degrees == float(raw["COG"])
        if raw["SOG"] == "102.3":
            assert row.sog_knots is None
    assert sum(r.cog_degrees is None for r in parsed.rows) >= record["cog_360_rows"]
