"""Velocity envelope, full-polygon buffering and every failure."""

import math
from datetime import timedelta

import numpy as np
import pytest
from conftest import WHEN, field_of
from pyproj import Geod
from shapely.geometry import MultiPolygon, box

from atlas_science.config import ScientificConfig
from atlas_science.preflight import Failure, preflight

GEOD = Geod(ellps="WGS84")
SLICK = box(71.99, 14.99, 72.01, 15.01)


@pytest.fixture
def config(config_data):
    def build(**transport) -> ScientificConfig:
        config_data["transport"].update(transport)
        return ScientificConfig.model_validate(config_data)

    return build


def codes(report) -> set[Failure]:
    return {finding.code for finding in report.failures}


def test_supported_case_and_velocity_envelope(config):
    report = preflight(field_of(), SLICK, WHEN, config())
    assert report.passed and not report.failures
    current, wind, bias = math.hypot(0.2, 0.1), math.hypot(5, 2), math.sqrt(2) * 0.30
    assert report.bias_magnitude_ms == pytest.approx(bias)
    assert report.v_bound_ms == pytest.approx(current + 0.04 * wind + bias)
    assert report.drift_distance_m == pytest.approx(report.v_bound_ms * 43200)
    assert report.stochastic_margin_m == pytest.approx(5 * math.sqrt(2 * 10 * 43200))
    assert report.interpolation_margin_m == pytest.approx(0.1 * 111_320)
    assert report.buffer_m == pytest.approx(
        report.drift_distance_m + report.interpolation_margin_m + report.stochastic_margin_m)
    assert report.window_start == WHEN - timedelta(hours=12)


def test_the_full_polygon_is_buffered_not_its_centroid(config):
    long_slick = box(71.8, 14.995, 72.2, 15.005)
    wide = field_of(lons=np.round(np.arange(70.0, 74.01, 0.1), 4))
    report = preflight(wide, long_slick, WHEN, config())
    d, required = report.buffer_m, report.required_domain
    for lon, azimuth, edge in ((72.2, 90, required.max_lon), (71.8, 270, required.min_lon)):
        expected = GEOD.fwd(lon, 15.0, azimuth, d)[0]
        assert edge == pytest.approx(expected, abs=0.002)
        assert (edge - expected) * (1 if azimuth == 90 else -1) >= 0  # never inside the circle
    north = GEOD.fwd(72.0, 15.005, 0, d)[1]
    assert required.max_lat == pytest.approx(north, abs=0.002) and required.max_lat >= north - 1e-6


def test_multipolygon_parts_extend_the_domain(config):
    two = MultiPolygon([SLICK, box(72.29, 14.99, 72.31, 15.01)])
    one = preflight(field_of(), SLICK, WHEN, config()).required_domain
    both = preflight(field_of(), two, WHEN, config()).required_domain
    assert both.max_lon == pytest.approx(one.max_lon + 0.3, abs=0.003)


@pytest.mark.parametrize(
    ("expected", "kwargs"),
    [
        (Failure.TIME_COVERAGE, {"hours": np.arange(-4.0, 1.01)}),
        (Failure.TIME_COVERAGE, {"hours": np.arange(-14.0, -0.99)}),
        (Failure.TIME_GAP, {"hours": np.r_[np.arange(-14.0, -7), np.arange(-4.0, 1.01)]}),
        (Failure.CADENCE_TOO_COARSE, {"hours": np.arange(-48.0, 24.1, 24.0)}),
        (Failure.SPATIAL_COVERAGE, {"lats": np.arange(14.8, 15.21, 0.1),
                                    "lons": np.arange(71.8, 72.21, 0.1)}),
        (Failure.MISSING_DATA, {"missing": lambda t, la, lo: np.isclose(lo, 72.3) & (t > -7200)}),
        (Failure.SLICK_ON_LAND, {"land": lambda la, lo: lo >= 72.05}),
    ],
)
def test_each_unsupported_case_is_blocked(config, expected, kwargs):
    report = preflight(field_of(**kwargs), SLICK, WHEN, config())
    assert not report.passed and expected in codes(report), report.failures


def test_missing_data_outside_the_domain_or_window_does_not_block(config):
    far = field_of(lons=np.round(np.arange(70.0, 74.01, 0.1), 4),
                   missing=lambda t, la, lo: lo < 70.5)
    assert preflight(far, SLICK, WHEN, config()).passed
    early = field_of(missing=lambda t, la, lo: t < -13 * 3600)
    assert preflight(early, SLICK, WHEN, config()).passed


def test_land_elsewhere_is_reported_not_failed(config):
    report = preflight(field_of(land=lambda la, lo: lo >= 72.45), SLICK, WHEN, config())
    assert report.passed and 0 < report.land_fraction_in_domain < 0.5


def test_reduced_horizon_needs_a_new_explicit_preflight(config):
    field = field_of(hours=np.arange(-7.0, 1.01))
    long = preflight(field, SLICK, WHEN, config())
    assert codes(long) == {Failure.TIME_COVERAGE} and long.horizon_hours == 12
    short = preflight(field, SLICK, WHEN, config(horizon_hours=6))
    assert short.passed and short.horizon_hours == 6 and short.buffer_m < long.buffer_m
