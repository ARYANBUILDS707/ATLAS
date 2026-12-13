"""Hypothesis selection, releases, masks, metrics and aggregation on hand-built cases."""

from datetime import timedelta

import numpy as np
import pytest
from conftest import WHEN, field_of
from pyproj import Geod
from shapely.geometry import box

from atlas_science.config import ScientificConfig
from atlas_science.density import Grid
from atlas_science.forward import (
    HypothesisResult,
    Shape,
    Status,
    evaluate_hypothesis,
    mask_metrics,
    observed_mask,
    plan_hypotheses,
    release_particles,
    select_bins,
    simulated_mask,
    summarize_candidate,
)
from atlas_science.interfaces import AisRecord
from atlas_science.matching import (
    Coverage,
    FitState,
    PositionStatus,
    Sample,
    VesselEvidence,
)
from atlas_science.preflight import clear

GEOD = Geod(ellps="WGS84")
START, END = WHEN - timedelta(hours=12), WHEN
SLICK = box(71.98, 14.99, 72.02, 15.01)
CRS = "+proj=laea +lat_0=15 +lon_0=72 +ellps=WGS84 +units=m +type=crs"
GRID = Grid(CRS, 1000.0, -50_000.0, -50_000.0, 100, 100)


@pytest.fixture
def config(config_data):
    def build(still=False, **sections) -> ScientificConfig:
        if still:
            config_data["transport"].update(
                windage_min=0, windage_max=0, current_bias_sigma_ms=0, current_bias_bound_ms=0,
                diffusivity_min_m2_s=0, diffusivity_max_m2_s=0)
        for section, values in sections.items():
            config_data[section].update(values)
        return ScientificConfig.model_validate(config_data)

    return build


def before(minutes) -> object:
    return WHEN - timedelta(minutes=minutes)


def track(*minutes, lon=72.0, lat=15.0, vessel="v", speed=0.0005) -> list[AisRecord]:
    """Reports moving slowly east, `speed` degrees of longitude per minute."""
    return [AisRecord(vessel, before(m), lon - speed * m, lat, None, None, "s", f"{vessel}@{m}")
            for m in sorted(minutes, reverse=True)]


def evidence(fits: dict[int, float], vessel="v", speed=0.0005) -> VesselEvidence:
    """`fits` maps minutes before the observation to f."""
    samples = tuple(
        Sample(time=before(m), status=PositionStatus.OBSERVED, unavailable=None,
               lon=72.0 - speed * m, lat=15.0, evidence=(f"{vessel}@{m}",), fit=fits[m],
               fit_state=FitState.VALUE, degraded_origin=False)
        for m in sorted(fits, reverse=True))
    coverage = Coverage(total_bins=73, eligible_bins=73, observed_bins=len(fits),
                        interpolated_bins=0, global_coverage=0.1, local_eligible_bins=None,
                        local_coverage=None, missing=())
    return VesselEvidence(vessel_id=vessel, samples=samples, best_time=None, best_fit=None,
                          coverage=coverage, anomalies=())


# Selection


def test_two_best_bins_at_least_30_minutes_apart_with_earliest_ties(config):
    vessel = evidence({200: 0.9, 210: 0.9, 190: 0.85, 180: 0.8, 100: 0.3, 60: 0.0})
    assert select_bins(vessel, config()) == [(before(210), 0.9), (before(180), 0.8)]
    assert select_bins(evidence({200: 0.9, 180: 0.8}), config()) == [(before(200), 0.9)]
    assert select_bins(evidence({200: 0.0}), config()) == []


def test_each_bin_schedules_point_and_moving_and_the_point_at_the_peak_is_best(config):
    records = track(*range(0, 301, 10))
    planned = plan_hypotheses(evidence({200: 0.9, 100: 0.5}), records, (START, END), config())
    assert [(h.bin_order, h.shape, h.best) for h in planned] == [
        (0, Shape.POINT, True), (0, Shape.MOVING, False),
        (1, Shape.POINT, False), (1, Shape.MOVING, False)]
    assert planned == plan_hypotheses(evidence({200: 0.9, 100: 0.5}), records[::-1],
                                      (START, END), config())
    moving = planned[1]
    offsets = [(before(200) - r.time).total_seconds() / 60 for r in moving.releases]
    assert offsets == [12.5, 7.5, 2.5, -2.5, -7.5, -12.5]
    for release in moving.releases:  # positions interpolated along the reports
        minutes = (WHEN - release.time).total_seconds() / 60
        assert release.lon == pytest.approx(72.0 - 0.0005 * minutes, abs=1e-6)


@pytest.mark.parametrize(
    ("minutes", "reported", "why"),
    [
        (200, [0, 100, 200], "not supported"),  # long gaps around the bin
        (200, list(range(200, 301, 10)), "not supported"),  # would need extrapolation
        (10, list(range(0, 61, 10)), "window"),  # would extend past the observation
        (715, list(range(600, 721, 5)), "window"),  # would start before the horizon
    ],
)
def test_unsupported_moving_releases_are_unavailable(config, minutes, reported, why):
    planned = plan_hypotheses(evidence({minutes: 0.9}), track(*reported), (START, END), config())
    point, moving = planned
    assert point.unavailable is None and len(point.releases) == 1
    assert moving.releases == () and why in moving.unavailable


# Simulation


def plans(minutes=120, reported=range(0, 301, 10), config_object=None):
    return plan_hypotheses(evidence({minutes: 0.9}), track(*reported), (START, END),
                           config_object)


def eastward(name, t, lat, lon):
    return np.full(t.shape, 0.4 if name == "u_current" else 0.0)


def test_point_and_moving_releases_drift_to_the_analytical_place(config):
    settings = config(still=True)
    clearance = clear(field_of(values=eastward), SLICK, WHEN, settings)
    point, moving = plans(config_object=settings)
    for hypothesis in (point, moving):
        (lon, lat, weight), problem = release_particles(clearance, hypothesis, WHEN, seed=1)
        assert problem is None and lon.size == 200 and weight.sum() == pytest.approx(1)
        expected = [GEOD.fwd(r.lon, r.lat, 90, 0.4 * (WHEN - r.time).total_seconds())[0]
                    for r in hypothesis.releases]
        assert lon.mean() == pytest.approx(np.mean(expected), abs=2e-4)
    (lon, _, _), _ = release_particles(clearance, point, WHEN, seed=1)
    assert np.ptp(lon) < 1e-9  # a point release without spreading stays a point


def test_equal_budget_seeded_and_independent_of_the_vessel(config):
    settings = config()
    clearance = clear(field_of(), SLICK, WHEN, settings)
    point, moving = plans(config_object=settings)
    for hypothesis in (point, moving):
        first = release_particles(clearance, hypothesis, WHEN, seed=3)[0]
        renamed = hypothesis.model_copy(update={"vessel_id": "another"})
        twin = release_particles(clearance, renamed, WHEN, seed=3)[0]
        assert first[0].size == 200
        np.testing.assert_array_equal(first[0], twin[0])  # common random numbers
        assert not np.array_equal(first[0], release_particles(clearance, hypothesis, WHEN, 4)[0][0])


def test_release_at_the_observation_time_is_not_transported(config):
    settings = config()
    clearance = clear(field_of(values=eastward), SLICK, WHEN, settings)
    point = plans(minutes=0, config_object=settings)[0]
    (lon, lat, _), _ = release_particles(clearance, point, WHEN, seed=1)
    assert np.all(lon == 72.0) and np.all(lat == 15.0) and lon.size == 200


def test_release_outside_the_preflighted_domain_is_invalid(config):
    settings = config()
    clearance = clear(field_of(), SLICK, WHEN, settings)
    point = plans(config_object=settings)[0]
    far = point.model_copy(
        update={"releases": (point.releases[0].model_copy(update={"lon": 73.9}),)})
    result, mask = evaluate_hypothesis(
        clearance, GRID, observed_mask(GRID, SLICK), far, WHEN, 1)
    assert result.status == Status.INVALID and "domain" in result.reason and mask is None
    assert result.iou is None


@pytest.mark.parametrize(("strip", "status", "degraded"), [
    (False, Status.VALID, False), (True, Status.INVALID, True)])
def test_particle_loss_gates(config, strip, status, degraded):
    settings = config(still=True)
    # A land strip between the release (71.75) and the slick; the slick itself stays on water.
    land = (lambda la, lo: np.isclose(lo, 71.8)) if strip else None
    clearance = clear(field_of(values=eastward, land=land), SLICK, WHEN, settings)
    point = plans(minutes=500, reported=range(460, 561, 10), config_object=settings)[0]
    result, _ = evaluate_hypothesis(
        clearance, GRID, observed_mask(GRID, SLICK), point, WHEN, 1)
    assert (result.status, result.degraded) == (status, degraded)
    assert result.survival == pytest.approx(0.0 if strip else 1.0)


# Masks and metrics


def mask(*cells) -> np.ndarray:
    values = np.zeros((GRID.ny, GRID.nx), bool)
    for row, column in cells:
        values[row, column] = True
    return values


def test_observed_mask_uses_cell_centres():
    # Cell centres are at +/-500 m from the grid origin: a slick 400 m around it holds none.
    frame = GRID.transformer()
    corners = [frame.transform(x, y, direction="INVERSE") for x, y in
               ((-400, -400), (400, 400))]
    small = box(corners[0][0], corners[0][1], corners[1][0], corners[1][1])
    assert not observed_mask(GRID, small).any()
    assert observed_mask(GRID, box(71.99, 14.99, 72.01, 15.01)).sum() == 4


def test_iou_centroid_distance_and_coverage():
    square = mask((10, 10), (10, 11), (11, 10), (11, 11))
    assert mask_metrics(GRID, square, square) == (1.0, 0.0, 1.0)
    iou, distance, coverage = mask_metrics(GRID, square, mask((30, 30)))
    assert (iou, coverage) == (0.0, 0.0) and distance > 25_000
    shifted = mask((10, 11), (10, 12), (11, 11), (11, 12))
    iou, distance, coverage = mask_metrics(GRID, square, shifted)
    assert (iou, distance, coverage) == (pytest.approx(2 / 6), pytest.approx(1000), 0.5)
    assert mask_metrics(GRID, mask(), square) is None
    assert mask_metrics(GRID, square, mask()) is None


def test_simulated_mask_is_the_90_percent_region_without_dilation(config):
    lon, lat = GRID.transformer().transform(
        np.r_[np.full(95, 500.0), np.full(5, 20_500.0)], np.full(100, 500.0), direction="INVERSE")
    weight = np.full(100, 0.01)
    cells, on_grid = simulated_mask(GRID, lon, lat, weight, config())
    assert cells.sum() == 1 and on_grid == pytest.approx(1)
    empty, on_grid = simulated_mask(GRID, lon[:0], lat[:0], weight[:0], config())
    assert not empty.any() and on_grid == 0


# Aggregation


def results(*values, best_status=Status.VALID, degraded=False) -> list[HypothesisResult]:
    """Synthetic hypothesis results: a float is a valid IoU, a Status is a failure."""
    settings_plan = evidence({200: 0.9, 100: 0.5})
    planned = plan_hypotheses(
        settings_plan, track(*range(0, 301, 10)), (START, END),
        ScientificConfig.model_validate(_CONFIG))
    listed = []
    for hypothesis, value in zip(planned, values, strict=True):
        status = value if isinstance(value, Status) else Status.VALID
        listed.append(HypothesisResult(
            hypothesis=hypothesis, status=status, reason=None, particles=200, survival=1.0,
            iou=None if isinstance(value, Status) else value, centroid_error_m=None,
            observed_coverage=None, degraded=degraded and hypothesis.best))
    return listed


_CONFIG: dict = {}


@pytest.fixture(autouse=True)
def _remember(config_data):
    _CONFIG.update(config_data)


def test_median_best_and_range_over_valid_hypotheses():
    candidate = summarize_candidate("v", results(0.1, 0.4, 0.2, 0.9))
    assert candidate.median_iou == pytest.approx(0.3)
    assert (candidate.min_iou, candidate.best_iou) == (0.1, 0.9)
    assert (candidate.scheduled, candidate.valid) == (4, 4) and candidate.evidence.usable


def test_scheduled_against_valid_and_the_best_hypothesis():
    half = summarize_candidate("v", results(0.3, Status.UNAVAILABLE, 0.5, Status.INVALID))
    assert (half.valid, half.invalid, half.unavailable) == (2, 1, 1)
    assert half.median_iou == pytest.approx(0.4) and half.evidence.usable
    few = summarize_candidate(
        "v", results(0.3, Status.UNAVAILABLE, Status.UNAVAILABLE, Status.UNAVAILABLE))
    assert few.median_iou == 0.3 and not few.evidence.usable
    no_best = summarize_candidate("v", results(Status.INVALID, 0.9, 0.9, 0.9))
    assert not no_best.evidence.usable  # the point release at the peak failed
    nothing = summarize_candidate("v", results(*[Status.INVALID] * 4))
    assert nothing.median_iou is None and nothing.best_iou is None


def test_degraded_best_hypothesis_is_carried_to_the_decision():
    assert summarize_candidate("v", results(0.5, 0.5, 0.5, 0.5, degraded=True)).evidence.degraded
