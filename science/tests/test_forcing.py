"""Provider validation, interpolation, land checks and coordinates."""

from datetime import timedelta

import numpy as np
import pytest
from conftest import NAMES, WHEN, field_of, forcing_dataset, netcdf
from pyproj import Geod

from atlas_science.coordinates import LocalFrame, displace
from atlas_science.forcing import ForcingError, NetcdfForcingProvider, summarize
from atlas_science.interfaces import Domain
from atlas_science.interpolation import Reason, crosses_land, sample, water_at

GEOD = Geod(ellps="WGS84")


def test_valid_file_loads_with_native_resolution():
    summary = summarize(field_of())
    assert summary.native_cadence_s == 3600 and summary.max_interval_s == 3600
    assert summary.grid_spacing_lat_deg == pytest.approx(0.1)
    assert (summary.min_lon, summary.max_lat) == (71.0, 16.0)
    assert summary.max_current_ms == pytest.approx(np.hypot(0.2, 0.1))
    assert summary.max_wind_ms == pytest.approx(np.hypot(5, 2))
    assert summary.includes_tides is True and summary.includes_stokes_drift is None
    assert summary.missing_fraction == 0 and summary.normalizations == ()


def broken(change) -> bytes:
    data = forcing_dataset()
    return netcdf(change(data))


def set_attr(data, name, key, value):
    data[name].attrs[key] = value
    return data


def with_times(data, values, units="seconds since 1970-01-01 00:00:00"):
    return data.assign_coords(time=("time", np.asarray(values, float), {"units": units}))


def with_axis(data, name, values):
    return data.assign_coords({name: np.asarray(values, float)})


@pytest.mark.parametrize(
    ("reason", "change"),
    [
        ("missing_variable", lambda d: d.drop_vars("v_wind")),
        ("missing_variable", lambda d: d.drop_vars("valid_mask")),
        ("invalid_dimensions", lambda d: d.transpose("lat", "time", "lon")),
        ("invalid_units", lambda d: set_attr(d, "u_current", "units", "cm/s")),
        ("invalid_units", lambda d: set_attr(d, "u_wind", "units", "knots")),
        ("invalid_time", lambda d: with_times(d, d.time.values[::-1])),
        ("invalid_time", lambda d: with_times(d, np.r_[d.time.values[0], d.time.values[:-1]])),
        ("invalid_time", lambda d: with_times(d, np.r_[np.nan, d.time.values[1:]])),
        ("invalid_time", lambda d: with_times(d, d.time.values,
                                              "seconds since 1970-01-01 00:00:00 +05:30")),
        ("invalid_time", lambda d: d.assign_attrs(time_zone="IST")),
        ("invalid_coordinates", lambda d: with_axis(d, "lat", np.r_[np.nan, d.lat.values[1:]])),
        ("invalid_coordinates", lambda d: with_axis(d, "lon", d.lon.values[::-1])),
        ("invalid_coordinates", lambda d: with_axis(d, "lat", d.lat.values + 80)),
        ("invalid_coordinates", lambda d: with_axis(d, "lon", np.linspace(170, 190, d.lon.size))),
        ("invalid_coordinates", lambda d: d.assign_attrs(crs="EPSG:3857")),
        ("invalid_surface_layer", lambda d: d.assign_attrs(surface_depth_m=10.0)),
        ("invalid_mask", lambda d: d.assign(water_mask=d.water_mask * 2)),
        ("inconsistent_mask", lambda d: d.assign(u_current=d.u_current.where(d.lat > 15))),
    ],
)
def test_invalid_files_rejected(reason, change):
    with pytest.raises(ForcingError) as error:
        NetcdfForcingProvider(broken(change))
    assert error.value.reason == reason


def test_surface_depth_is_required():
    data = forcing_dataset()
    del data.attrs["surface_depth_m"]
    with pytest.raises(ForcingError, match="surface_depth_m"):
        NetcdfForcingProvider(netcdf(data))


@pytest.mark.parametrize("content", [b"", b"not netcdf", b"\x89HDF\r\n\x1a\n" + b"0" * 64,
                                     b"CDF\x01", b"CDF\x02" + b"\xff" * 200])
def test_unreadable_or_unsupported_content(content):
    with pytest.raises(ForcingError) as error:
        NetcdfForcingProvider(content)
    assert error.value.reason in ("unsupported_format", "unreadable")


def test_only_listed_conventions_are_normalized_and_recorded():
    data = forcing_dataset(values=lambda n, t, la, lo: la / 100)
    flipped = data.isel(lat=slice(None, None, -1))
    set_attr(flipped, "u_current", "units", "m s-1")
    field = NetcdfForcingProvider(netcdf(flipped)).field
    assert np.all(np.diff(field.lats) > 0)
    assert field.u_current[0, 0, 0] == pytest.approx(0.14)  # values moved with the axis
    assert len(field.provenance["normalizations"]) == 2
    west = field_of(lons=np.arange(289.0, 291.01, 0.5))
    assert west.lons[0] == -71.0 and "0..360" in west.provenance["normalizations"][0]


def test_load_returns_the_bracketing_subset():
    provider = NetcdfForcingProvider(netcdf(forcing_dataset()))
    part = provider.load(Domain(71.55, 14.55, 72.05, 15.0,
                                WHEN - timedelta(hours=2, minutes=30), WHEN))
    assert part.lons[0] <= 71.55 and part.lons[-1] >= 72.05
    assert (part.times[0], part.times[-1]) == (WHEN - timedelta(hours=3), WHEN)
    assert part.u_current.shape == (len(part.times), part.lats.size, part.lons.size)


def linear(name, t, lat, lon):
    """Exactly reproducible by bilinear-in-space, linear-in-time interpolation."""
    scale = {"u_current": 1, "v_current": 2, "u_wind": 3, "v_wind": 4}[name]
    hours = (t - WHEN.timestamp()) / 3600
    return scale * (0.3 * (lon - 72) - 0.2 * (lat - 15) + 0.5 * (lon - 72) * (lat - 15)
                    + 0.01 * hours)


def test_bilinear_and_temporal_interpolation_are_analytic():
    field = field_of(values=linear)
    rng = np.random.default_rng(1)
    lon, lat = rng.uniform(71, 73, 500), rng.uniform(14, 16, 500)
    seconds = WHEN.timestamp() + rng.uniform(-14, 1, 500) * 3600
    result = sample(field, lon, lat, seconds)
    assert result.valid.all() and set(result.reason) == {Reason.OK}
    for name in NAMES:
        np.testing.assert_allclose(getattr(result, name), linear(name, seconds, lat, lon),
                                   atol=1e-10)


def test_batched_queries_equal_one_at_a_time():
    field = field_of(values=linear, land=lambda la, lo: lo > 72.75)
    lon, lat = np.linspace(70.9, 72.9, 37), np.linspace(13.9, 15.9, 37)
    batch = sample(field, lon, lat, WHEN - timedelta(minutes=90))
    singles = [sample(field, x, y, WHEN - timedelta(minutes=90))
               for x, y in zip(lon, lat, strict=True)]
    assert np.array_equal(batch.reason, [int(s.reason) for s in singles])
    np.testing.assert_array_equal(batch.u_wind, [float(s.u_wind) for s in singles])


def test_grid_nodes_and_edges_are_exact_and_inclusive():
    field = field_of(values=linear)
    for lon, lat, hours in ((71.0, 14.0, -14), (73.0, 16.0, 1), (72.3, 15.7, -3)):
        time = WHEN + timedelta(hours=hours)
        result = sample(field, lon, lat, time)
        assert result.valid
        assert float(result.u_current) == pytest.approx(
            linear("u_current", time.timestamp(), lat, lon), abs=1e-10)


@pytest.mark.parametrize(
    ("lon", "lat", "hours", "reason"),
    [
        (70.999, 15, 0, Reason.OUTSIDE_SPACE),
        (72, 16.001, 0, Reason.OUTSIDE_SPACE),
        (np.nan, 15, 0, Reason.OUTSIDE_SPACE),
        (72, 15, 1.001, Reason.OUTSIDE_TIME),
        (72, 15, -14.001, Reason.OUTSIDE_TIME),
    ],
)
def test_no_extrapolation(lon, lat, hours, reason):
    result = sample(field_of(), lon, lat, WHEN + timedelta(hours=hours))
    assert not result.valid and result.reason == reason and np.isnan(result.u_current)


def test_unsupported_temporal_gap():
    field = field_of(hours=[-6, -5, -4, -1, 0, 1])
    assert sample(field, 72, 15, WHEN - timedelta(hours=2)).reason == Reason.TIME_GAP
    for hours in (-4, -1, -5.5):  # the gap's own endpoints remain usable
        assert sample(field, 72, 15, WHEN + timedelta(hours=hours)).valid


def test_missing_values_are_never_filled():
    node = lambda t, la, lo: np.isclose(la, 15.0) & np.isclose(lo, 72.0) & np.isclose(t, -3600)
    field = field_of(missing=node)
    hit = sample(field, 72.05, 15.05, WHEN - timedelta(minutes=30))
    assert hit.reason == Reason.MISSING and np.isnan(hit.u_current)
    assert sample(field, 72.05, 15.05, WHEN).valid  # the missing time has zero weight
    assert sample(field, 72.1, 15.05, WHEN - timedelta(hours=1)).valid  # so does the node


def test_land_locations_are_invalid_and_exact_nodes_stand_alone():
    field = field_of(land=lambda la, lo: lo >= 72.45)
    lon = np.array([72.39, 72.4, 72.41, 72.6])
    result = sample(field, lon, np.full(4, 15.05), WHEN)
    assert list(result.reason) == [Reason.OK, Reason.OK, Reason.LAND, Reason.LAND]
    water, inside = water_at(field, lon, np.full(4, 15.05))
    assert list(water) == [True, True, False, False] and inside.all()


def test_segments_crossing_land():
    field = field_of(land=lambda la, lo: np.isclose(lo, 72.0) & np.isclose(la, 15.0))
    lon0 = np.array([71.85, 71.85, 71.95, 71.85, 72.95])
    lat0 = np.array([15.05, 15.25, 14.85, 14.95, 15.0])
    lon1 = np.array([72.15, 72.15, 72.15, 71.85, 73.05])
    lat1 = np.array([15.05, 15.25, 15.05, 15.05, 15.0])
    land, outside = crosses_land(field, lon0, lat0, lon1, lat1)
    assert list(land) == [True, False, True, False, False]
    assert list(outside) == [False, False, False, False, True]


def test_segment_check_agrees_with_very_dense_sampling():
    field = field_of(land=lambda la, lo: (np.round(la * 10) % 7 == 0) & (np.round(lo * 10) % 5 == 0))
    rng = np.random.default_rng(4)
    lon0, lat0 = rng.uniform(71.4, 72.6, 400), rng.uniform(14.4, 15.6, 400)
    lon1, lat1 = lon0 + rng.uniform(-0.35, 0.35, 400), lat0 + rng.uniform(-0.35, 0.35, 400)
    land, outside = crosses_land(field, lon0, lat0, lon1, lat1)
    s = np.linspace(0, 1, 4001)
    water, _ = water_at(field, lon0[:, None] + (lon1 - lon0)[:, None] * s,
                        lat0[:, None] + (lat1 - lat0)[:, None] * s)
    dense = (~water).any(axis=1)
    assert not outside.any() and 50 < land.sum() < 350
    assert np.all(land[dense])  # nothing that sampling finds is missed
    assert np.sum(land & ~dense) <= 4  # extras are corner clips shorter than the sample spacing


def test_geodesic_displacement_in_known_directions():
    east, north = np.array([1000.0, 0.0, -600.0, 0.0]), np.array([0.0, 2000.0, 800.0, 0.0])
    lon, lat = displace(np.full(4, 72.0), np.full(4, 15.0), east, north)
    azimuth, _, distance = GEOD.inv(np.full(4, 72.0), np.full(4, 15.0), lon, lat)
    np.testing.assert_allclose(distance, [1000, 2000, 1000, 0], atol=1e-6)
    # Constant heading: the starting azimuth differs from it by half the meridian convergence.
    np.testing.assert_allclose(azimuth[:3], [90, 0, -36.8698976], atol=2e-3)
    assert lat[0] == pytest.approx(15.0, abs=1e-9)  # due east stays on the parallel
    assert (lon[3], lat[3]) == (72.0, 15.0)  # exactly stationary
    assert lon[1] == pytest.approx(72.0) and lat[1] > 15.0


def test_local_frame_round_trip():
    frame = LocalFrame(72.0, 15.0)
    lon, lat = np.linspace(71, 73, 9), np.linspace(14, 16, 9)
    back_lon, back_lat = frame.to_degrees(*frame.to_metres(lon, lat))
    np.testing.assert_allclose(back_lon, lon, atol=1e-9)
    np.testing.assert_allclose(back_lat, lat, atol=1e-9)
    x, y = frame.to_metres(*GEOD.fwd(72, 15, 90, 50_000)[:2])
    assert (x, y) == (pytest.approx(50_000, abs=1e-3), pytest.approx(0, abs=1e-3))
