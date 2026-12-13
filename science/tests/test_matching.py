"""Positions, disk compatibility, coverage and anomalies against hand-built cases."""

import math
from datetime import timedelta

import numpy as np
import pytest
from conftest import WHEN
from pyproj import Geod

from atlas_science.config import ScientificConfig
from atlas_science.density import Grid, OriginDensity, Quality
from atlas_science.interfaces import AisRecord
from atlas_science.matching import (
    AnomalyType,
    FitState,
    PositionStatus,
    Unavailable,
    correlate,
    disk_compatibility,
)

GEOD = Geod(ellps="WGS84")
CRS = "+proj=laea +lat_0=15 +lon_0=72 +ellps=WGS84 +units=m +type=crs"
GRID = Grid(CRS, 1000.0, -20_000.0, -20_000.0, 40, 40)
TIMES = tuple(WHEN - timedelta(minutes=10 * k) for k in range(13))  # backtrack order, 2 h
KNOT = 1852 / 3600


@pytest.fixture
def config(config_data):
    def build(**matching) -> ScientificConfig:
        config_data["matching"].update(matching)
        return ScientificConfig.model_validate(config_data)

    return build


def cell(x_m, y_m):
    return int((y_m - GRID.y0) // 1000), int((x_m - GRID.x0) // 1000)


def origin(spots=None, quality=None) -> OriginDensity:
    """All mass in the cell just north-east of the grid centre unless stated otherwise."""
    values = np.zeros((13, 40, 40))
    for index in range(13):
        for (x, y), mass in (spots or {(500, 500): 1.0}).items():
            values[index][cell(x, y)] = mass
    quality = np.full(13, Quality.NORMAL, np.int8) if quality is None else np.asarray(quality)
    values[quality == Quality.INVALID] = np.nan
    ones = np.ones(13)
    return OriginDensity(GRID, values, ones, ones, ones * 0, quality)


def lonlat(x_m, y_m):
    return GRID.transformer().transform(x_m, y_m, direction="INVERSE")


def report(minutes_before, x=500.0, y=500.0, vessel="v", name=None) -> AisRecord:
    lon, lat = lonlat(x, y)
    return AisRecord(vessel, WHEN - timedelta(minutes=minutes_before), lon, lat, None, None,
                     "s", name or f"{vessel}@{minutes_before}")


def one(records, config, density=None):
    (vessel,) = correlate(TIMES, density or origin(), records, config())
    return vessel


def at(vessel, minutes_before):
    time = WHEN - timedelta(minutes=minutes_before)
    return next(s for s in vessel.samples if s.time == time)


def fit_at(x, y, radius=1000.0, density=None):
    values = origin().density[0] if density is None else density
    return float(disk_compatibility(GRID, values, np.array([x]), np.array([y]), radius)[0])


# Positions


def test_exact_reports_are_observed_and_keep_their_evidence(config):
    vessel = one([report(20), report(30)], config)
    sample = at(vessel, 20)
    assert sample.status == PositionStatus.OBSERVED and sample.evidence == ("v@20",)
    assert [s.time for s in vessel.samples] == sorted(TIMES)


def test_interpolation_follows_the_geodesic_by_time_fraction(config):
    a, b = report(45, x=0, y=0), report(20, x=6000, y=2000)
    sample = at(one([a, b], config), 30)
    azimuth, _, distance = GEOD.inv(a.lon, a.lat, b.lon, b.lat)
    lon, lat, _ = GEOD.fwd(a.lon, a.lat, azimuth, distance * 15 / 25)
    assert sample.status == PositionStatus.INTERPOLATED
    assert (sample.lon, sample.lat) == (pytest.approx(lon), pytest.approx(lat))
    assert sample.evidence == ("v@45", "v@20")


@pytest.mark.parametrize(("minutes", "status"), [(30, PositionStatus.INTERPOLATED),
                                                 (31, PositionStatus.UNAVAILABLE)])
def test_gap_limit_is_inclusive_at_30_minutes(config, minutes, status):
    sample = at(one([report(20 + minutes), report(20)], config), 40)
    assert sample.status == status
    if status == PositionStatus.UNAVAILABLE:
        assert sample.unavailable == Unavailable.GAP
        assert sample.lon is None and sample.fit is None
        assert sample.fit_state == FitState.NO_POSITION


@pytest.mark.parametrize(("knots", "status"), [(39.9, PositionStatus.INTERPOLATED),
                                               (40.1, PositionStatus.UNAVAILABLE)])
def test_implied_speed_cap(config, knots, status):
    lon, lat = lonlat(0, 0)
    far_lon, far_lat, _ = GEOD.fwd(lon, lat, 90, knots * KNOT * 1200)
    records = [AisRecord("v", WHEN - timedelta(minutes=40), lon, lat, None, None, "s", "a"),
               AisRecord("v", WHEN - timedelta(minutes=20), far_lon, far_lat, None, None, "s", "b")]
    vessel = one(records, config)
    assert at(vessel, 30).status == status
    assert at(vessel, 40).status == PositionStatus.OBSERVED  # the reports themselves remain
    flagged = [a for a in vessel.anomalies if a.type == AnomalyType.IMPLAUSIBLE_SPEED]
    assert bool(flagged) == (knots > 40)


def test_no_extrapolation(config):
    vessel = one([report(60), report(40)], config)
    for minutes in (120, 70, 30, 0):
        sample = at(vessel, minutes)
        assert sample.unavailable == Unavailable.NO_BRACKET and sample.lon is None


def test_a_single_report_is_used_only_at_its_own_instant(config):
    vessel = one([report(50)], config)
    assert [s.status for s in vessel.samples].count(PositionStatus.OBSERVED) == 1
    assert vessel.coverage.global_coverage == pytest.approx(1 / 13)


# Compatibility


def test_disk_average_is_normalized_by_its_maximum():
    assert fit_at(500, 500) == 1.0
    values = [fit_at(500 + d, 500) for d in (0, 400, 800, 1200, 1600, 2400, 5000)]
    assert values == sorted(values, reverse=True) and values[-1] == 0.0
    assert all(0 <= v <= 1 for v in values)
    assert 0 < fit_at(1900, 500) < 1


def test_disk_average_matches_a_direct_count():
    """The disk of sub-cell centres around the query, counted directly against the one-cell mass."""

    def covered(dx, dy, radius=1000):
        total = 0
        steps = range(-int(radius // 200), int(radius // 200) + 1)
        for i in steps:
            for j in steps:
                if (i * 200) ** 2 + (j * 200) ** 2 <= radius**2:
                    # sub-cell centre relative to the centre of the occupied 1 km cell
                    total += abs(dx + i * 200) <= 400 and abs(dy + j * 200) <= 400
        return total

    peak = max(covered(i * 200, j * 200) for i in range(-8, 9) for j in range(-8, 9))
    for dx, dy in ((0, 0), (600, 0), (1000, 400), (1400, 0), (-800, -800)):
        assert fit_at(500 + dx, 500 + dy) == pytest.approx(covered(dx, dy) / peak, abs=1e-9)


@pytest.mark.parametrize("radius", [500, 1000, 2000])
def test_tolerance_radii(radius):
    reach = max(d for d in range(0, 6000, 100) if fit_at(500 + d, 500, radius) > 0)
    # The cell's outermost sub-cell centre is 400 m from its own centre.
    assert radius + 300 <= reach <= radius + 600
    assert fit_at(500, 500, radius) == 1.0


def test_two_clusters_are_scaled_by_the_stronger_one():
    density = origin({(500, 500): 0.75, (8500, 500): 0.25}).density[0]
    assert fit_at(500, 500, density=density) == 1.0
    assert fit_at(8500, 500, density=density) == pytest.approx(1 / 3)


def test_off_the_grid_is_zero():
    assert fit_at(10_000_000, 0) == 0.0


def test_zero_missing_and_unsupported_are_distinct(config):
    quality = np.full(13, Quality.NORMAL, np.int8)
    quality[2], quality[3] = Quality.INVALID, Quality.DEGRADED  # 20 and 30 minutes back
    records = [report(m, x=15_000) for m in (10, 20, 30, 40)] + [report(100, x=15_000)]
    vessel = one(records, config, origin(quality=quality))
    assert (at(vessel, 10).fit, at(vessel, 10).fit_state) == (0.0, FitState.VALUE)
    assert (at(vessel, 80).fit, at(vessel, 80).fit_state) == (None, FitState.NO_POSITION)
    assert (at(vessel, 20).fit, at(vessel, 20).fit_state) == (None, FitState.NO_ORIGIN_SUPPORT)
    assert at(vessel, 30).degraded_origin and at(vessel, 30).fit == 0.0
    assert vessel.best_time is None and vessel.best_fit is None  # all zero: no compatible time
    assert vessel.coverage.local_coverage is None


def test_invalid_slices_never_contribute(config):
    quality = np.full(13, Quality.INVALID, np.int8)
    vessel = one([report(m) for m in range(0, 121, 10)], config, origin(quality=quality))
    assert all(s.fit is None for s in vessel.samples) and vessel.best_fit is None
    assert vessel.coverage.eligible_bins == 0 and vessel.coverage.global_coverage == 1


def test_correct_time_beats_wrong_time(config):
    """The source area is only occupied 60 minutes before the observation."""
    values = np.zeros((13, 40, 40))
    for index in range(13):
        values[index][cell(500 + (index - 6) * 3000, 500)] = 1.0
    ones = np.ones(13)
    density = OriginDensity(GRID, values, ones, ones, ones * 0, np.zeros(13, np.int8))

    def passing(vessel, when):  # a 12 knot eastbound pass through the origin at `when`
        return [report(m, x=500 + (when - m) * 60 * 12 * KNOT, vessel=vessel)
                for m in range(0, 121, 10)]

    right, wrong = correlate(TIMES, density, passing("a", 60) + passing("b", 100), config())
    assert right.best_fit == 1.0 and right.best_time == WHEN - timedelta(minutes=60)
    assert at(wrong, 60).fit == 0.0
    assert wrong.best_fit is None or wrong.best_fit < 0.5


# Coverage, anomalies, cadence, ordering


def test_coverage_counts_and_missing_intervals(config):
    quality = np.full(13, Quality.NORMAL, np.int8)
    quality[1] = Quality.INVALID  # 10 minutes back
    records = [report(m) for m in (0, 10, 20, 35, 80, 90, 100)]
    coverage = one(records, config, origin(quality=quality)).coverage
    assert (coverage.total_bins, coverage.eligible_bins) == (13, 12)
    assert (coverage.observed_bins, coverage.interpolated_bins) == (6, 1)  # 30 min interpolated
    assert coverage.global_coverage == pytest.approx(7 / 13)
    missing = [((WHEN - i.start).total_seconds() / 60, (WHEN - i.end).total_seconds() / 60,
                i.reason) for i in coverage.missing]
    assert missing == [(120, 110, Unavailable.NO_BRACKET), (70, 40, Unavailable.GAP)]


def test_local_coverage_uses_eligible_bins_around_the_best_time(config):
    spot = origin()
    far = np.zeros((40, 40))
    far[cell(15_000, 500)] = 1
    spot.density[[i for i in range(13) if i != 6]] = far  # compatible only 60 minutes back
    records = [report(m) for m in (60, 70)]  # best at 60; window 30..90 has 7 bins
    vessel = one(records, config, spot)
    assert vessel.best_time == WHEN - timedelta(minutes=60)
    assert vessel.coverage.local_eligible_bins == 7
    assert vessel.coverage.local_coverage == pytest.approx(2 / 7)


def test_anomalies_are_context_and_never_change_fit(config):
    gappy = [report(m) for m in (0, 10, 100, 110)]
    steady = [report(m, vessel="w") for m in range(0, 121, 10)]
    first, second = correlate(TIMES, origin(), gappy + steady, config())
    (gap,) = [a for a in first.anomalies if a.type == AnomalyType.REPORTING_GAP]
    assert gap.value == 90 and gap.other_vessels_reporting == 1
    assert gap.evidence == ("v@100", "v@10")
    for minutes in (0, 10, 100, 110):
        assert at(first, minutes).fit == at(second, minutes).fit == 1.0
    assert at(first, 50).fit is None and at(second, 50).fit == 1.0
    assert first.best_fit == second.best_fit  # a gap earns nothing
    assert second.anomalies == ()


def test_abrupt_course_change(config):
    turn = [report(30, x=0, y=0), report(20, x=3000, y=0), report(10, x=3000, y=3000)]
    vessel = one(turn, config)
    (change,) = vessel.anomalies
    assert change.type == AnomalyType.COURSE_CHANGE and change.value == pytest.approx(90, abs=1)
    drifting = [report(30, x=0), report(20, x=100), report(10, x=100, y=600)]
    assert one(drifting, config).anomalies == ()  # too slow to be meaningful
    gentle = [report(30, x=0), report(20, x=3000), report(10, x=6000, y=1500)]
    assert one(gentle, config).anomalies == ()


def test_five_minute_matching_needs_a_five_minute_transport_step(config):
    with pytest.raises(ValueError, match="whole multiple"):
        one([report(10)], lambda: config(interval_s=300))
    every_other = one([report(20)], lambda: config(interval_s=1200))
    assert len(every_other.samples) == 7


def test_output_is_ordered_and_repeatable(config):
    records = [report(20, vessel=v) for v in ("b", "a", "c")]
    first = correlate(TIMES, origin(), records, config())
    assert [v.vessel_id for v in first] == ["a", "b", "c"]
    assert correlate(TIMES, origin(), records[::-1], config()) == first
    assert correlate(TIMES, origin(), [], config()) == ()
    assert math.isfinite(first[0].best_fit)
