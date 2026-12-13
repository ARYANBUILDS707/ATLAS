"""RK4 against closed-form solutions that do not use the generator's own radius formulas."""

import numpy as np
import pytest
from pyproj import Geod, Transformer

from atlas_evaluation.fields import random_fields
from atlas_evaluation.geo import distance_m
from atlas_evaluation.transport import Fluctuation, integrate

GEOD = Geod(ellps="WGS84")
ECEF = Transformer.from_crs("EPSG:4979", "EPSG:4978", always_xy=True)
E = 0.0818191908426215
HOURS = 12 * 3600.0
LON0, LAT0 = 70.0, 15.0


def constant(u, v):
    return lambda lon, lat, t: (np.full_like(lon, u), np.full_like(lat, v))


def run(velocity, seconds=HOURS, dt=60.0, **options):
    lon, lat, _ = integrate(velocity, np.array([LON0]), np.array([LAT0]), 0.0, seconds, dt=dt,
                            **options)
    return lon[0], lat[0]


def meridian(distance):
    return GEOD.fwd(LON0, LAT0, 0.0, distance)[1]


def test_northward_matches_the_meridian_arc():
    lon, lat = run(constant(0.0, 0.5))
    assert distance_m(lon, lat, LON0, meridian(0.5 * HOURS)) < 1.0


def test_eastward_matches_the_parallel_circle():
    x, y, _ = ECEF.transform(LON0, LAT0, 0.0)
    expected = LON0 + np.degrees(0.5 * HOURS / np.hypot(x, y))
    lon, lat = run(constant(0.5, 0.0))
    assert distance_m(lon, lat, expected, LAT0) < 1.0


def test_oblique_flow_matches_the_rhumb_line():
    u, v = 0.4, 0.3
    lat1 = meridian(v * HOURS)

    def isometric(lat):
        s = np.sin(np.radians(lat))
        return np.arctanh(s) - E * np.arctanh(E * s)

    expected = LON0 + np.degrees(u / v * (isometric(lat1) - isometric(LAT0)))
    lon, lat = run(constant(u, v))
    assert distance_m(lon, lat, expected, lat1) < 1.0


def test_zero_velocity_without_spreading_is_exactly_stationary():
    lon, lat = run(constant(0.0, 0.0), fluctuation=Fluctuation(0.0, 1800.0))
    assert (lon, lat) == (LON0, LAT0)


def test_fourth_order_convergence_on_a_varying_field():
    fields = random_fields(np.random.default_rng(3), LON0, LAT0)
    velocity = fields.velocity(0.02)
    reference = run(velocity, dt=30.0)
    coarse = distance_m(*run(velocity, dt=3600.0), *reference)
    fine = distance_m(*run(velocity, dt=1800.0), *reference)
    assert 10 < coarse / fine < 24  # halving the step divides the error by about 16


def test_spreading_is_seeded_and_particles_wait_for_their_release():
    lon0, lat0 = np.full(500, LON0), np.full(500, LAT0)
    release = np.where(np.arange(500) < 250, 0.0, HOURS)

    def spread(seed):
        return integrate(constant(0.0, 0.0), lon0, lat0, release, HOURS,
                         fluctuation=Fluctuation(0.06, 1800.0),
                         rng=np.random.default_rng(seed))[0]

    first = spread(1)
    assert np.array_equal(first, spread(1)) and not np.array_equal(first, spread(2))
    assert np.std(first[:250]) > 0 and np.all(first[250:] == LON0)


def test_current_eddies_are_divergence_free():
    fields = random_fields(np.random.default_rng(5), LON0, LAT0)
    h = 1e-4
    lon, lat = np.linspace(69.7, 70.3, 7), np.linspace(14.7, 15.3, 7)
    dx = h * 111320.0 * np.cos(np.radians(LAT0))
    du = (fields.current(lon + h, lat, 0)[0] - fields.current(lon - h, lat, 0)[0]) / (2 * dx)
    dv = (fields.current(lon, lat + h, 0)[1] - fields.current(lon, lat - h, 0)[1]) / (
        2 * h * 110574.0)
    assert np.max(np.abs(du + dv)) < 1e-9
