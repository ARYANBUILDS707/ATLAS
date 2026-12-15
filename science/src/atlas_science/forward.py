"""Candidate-specific forward consistency (V3 p11-12).

Hypotheses are fixed from the preliminary ranking before anything is simulated:

- release bins: the vessel's peak time t*, then its highest f at least the configured separation
  from t*; the earliest wins ties;
- per bin, a point release at the bin time and a moving release over bin +/- half its duration.
  A moving release needs a supported position at every instant; otherwise it is UNAVAILABLE and
  still counts as scheduled;
- the best hypothesis, which must be valid for a supported lead, is the point release at t*.

Every hypothesis gets the same particle count and the same member parameters. Noise seeds depend on
the shape, bin order and release instant but never on the vessel, so vessels are compared under
common random numbers. Masks use the backtrack's grid: the observed slick by the cell-centre rule,
the simulation by its fixed 90% highest-density region. Consistency shares the transport model and
is not independent verification of a source.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict
from scipy import ndimage
from shapely.geometry import MultiPolygon, Polygon

from atlas_science.config import ScientificConfig
from atlas_science.decision import ForwardEvidence, Outcome, decide
from atlas_science.density import Grid, mass_region
from atlas_science.interfaces import AisRecord, ForcingField, Particles
from atlas_science.interpolation import sample
from atlas_science.matching import (
    FitState,
    PositionStatus,
    VesselEvidence,
    positions_at,
)
from atlas_science.preflight import Clearance, clear
from atlas_science.ranking import PreliminaryRanking
from atlas_science.transport import simulate
from atlas_science.uncertainty import sample_members

MASS_LEVEL = 0.9  # V3 p12, fixed
RELEASE_SPACING_S = 300.0  # release instants of a moving release
_FORWARD_STREAM = 3
_EPS = 1e-12


class Shape(StrEnum):
    POINT = "point"
    MOVING = "moving"


class Status(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"  # simulated but rejected
    UNAVAILABLE = "UNAVAILABLE"  # could not be constructed from the reports


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Release(_Frozen):
    time: datetime
    lon: float
    lat: float


class Hypothesis(_Frozen):
    vessel_id: str
    bin_order: int  # 0 is the peak bin
    shape: Shape
    bin_time: datetime
    bin_fit: float
    best: bool
    releases: tuple[Release, ...]  # empty when unavailable
    unavailable: str | None = None


class HypothesisResult(_Frozen):
    hypothesis: Hypothesis
    status: Status
    reason: str | None
    particles: int
    survival: float | None  # alive and on the grid at the observation time
    iou: float | None
    centroid_error_m: float | None
    observed_coverage: float | None
    degraded: bool


class CandidateForward(_Frozen):
    vessel_id: str
    hypotheses: tuple[HypothesisResult, ...]
    scheduled: int
    valid: int
    invalid: int
    unavailable: int
    median_iou: float | None  # F
    best_iou: float | None
    min_iou: float | None
    evidence: ForwardEvidence


@dataclass(frozen=True)
class ForwardResult:
    grid: Grid
    observed: np.ndarray  # (ny, nx) bool
    masks: tuple[np.ndarray, ...]  # one per simulated hypothesis, in `simulated` order
    simulated: tuple[tuple[str, int, str], ...]  # (vessel, bin order, shape)
    candidates: tuple[CandidateForward, ...]
    outcome: Outcome


# Selection


def select_bins(vessel: VesselEvidence, config: ScientificConfig) -> list[tuple[datetime, float]]:
    """Best supported release bins, most compatible first, separated in time."""
    supported = sorted(
        ((s.time, s.fit) for s in vessel.samples if s.fit_state == FitState.VALUE and s.fit > 0),
        key=lambda item: (-item[1], item[0]),
    )
    gap = timedelta(minutes=config.forward.release_bin_separation_minutes)
    chosen: list[tuple[datetime, float]] = []
    for time, fit in supported:
        if len(chosen) == config.forward.release_bins_per_candidate:
            break
        if all(abs(time - other) >= gap for other, _ in chosen):
            chosen.append((time, fit))
    return chosen


def _moving(records, bin_time, start, end, config) -> tuple[tuple[Release, ...], str | None]:
    half = timedelta(minutes=config.forward.moving_release_minutes / 2)
    if bin_time - half < start or bin_time + half > end:
        return (), "release window leaves the investigation window"
    count = max(round(2 * half.total_seconds() / RELEASE_SPACING_S), 1)
    step = 2 * half / count
    instants = [bin_time - half + step * (i + 0.5) for i in range(count)]
    wanted = [bin_time - half, *instants, bin_time + half]  # the ends must be supported too
    status, lon, lat = positions_at(records, [t.timestamp() for t in wanted], config)
    if np.any(status == PositionStatus.UNAVAILABLE):
        return (), "the AIS track is not supported across the release window"
    return tuple(
        Release(time=t, lon=float(x), lat=float(y))
        for t, x, y in zip(instants, lon[1:-1], lat[1:-1], strict=True)
    ), None


def plan_hypotheses(
    vessel: VesselEvidence,
    records: Sequence[AisRecord],
    window: tuple[datetime, datetime],
    config: ScientificConfig,
) -> list[Hypothesis]:
    """All scheduled hypotheses of one vessel: two per selected release bin."""
    planned = []
    positions = {s.time: s for s in vessel.samples}
    for order, (time, fit) in enumerate(select_bins(vessel, config)):
        here = positions[time]
        common = dict(vessel_id=vessel.vessel_id, bin_order=order, bin_time=time, bin_fit=fit)
        planned.append(Hypothesis(
            shape=Shape.POINT, best=order == 0,
            releases=(Release(time=time, lon=here.lon, lat=here.lat),), **common))
        releases, why = _moving(records, time, *window, config)
        planned.append(Hypothesis(
            shape=Shape.MOVING, best=False, releases=releases, unavailable=why, **common))
    return planned


# Footprints and metrics


def observed_mask(grid: Grid, slick: Polygon | MultiPolygon) -> np.ndarray:
    """Cells whose centre lies in the slick."""
    x, y = np.meshgrid(grid.x_centres, grid.y_centres)
    lon, lat = grid.transformer().transform(x, y, direction="INVERSE")
    return shapely.intersects_xy(slick, lon, lat)


def simulated_mask(
    grid: Grid, lon: np.ndarray, lat: np.ndarray, weight: np.ndarray, config: ScientificConfig
) -> tuple[np.ndarray, float]:
    """(90% mass region of the given survivors, their on-grid weight)."""
    mask = np.zeros((grid.ny, grid.nx), bool)
    if lon.size == 0:
        return mask, 0.0
    x, y = grid.transformer().transform(lon, lat)
    column, row, inside = grid.cells(np.asarray(x), np.asarray(y))
    on_grid = float(weight[inside].sum())
    if on_grid <= 0:
        return mask, 0.0
    histogram = np.zeros((grid.ny, grid.nx))
    np.add.at(histogram, (row[inside], column[inside]), weight[inside])
    sigma = (config.density.smoothing_m or 0.0) / grid.cell_m
    if sigma > 0:
        histogram = ndimage.gaussian_filter(histogram, sigma, mode="reflect")
    return mass_region(grid, histogram / histogram.sum(), MASS_LEVEL).cells, on_grid


def mask_metrics(grid: Grid, observed: np.ndarray, simulated: np.ndarray):
    """(IoU, centroid distance in metres, observed coverage), or None if either mask is empty."""
    if not observed.any() or not simulated.any():
        return None
    both = np.count_nonzero(observed & simulated)

    def centroid(mask):
        rows, columns = np.nonzero(mask)
        return grid.x_centres[columns].mean(), grid.y_centres[rows].mean()

    (ax, ay), (bx, by) = centroid(observed), centroid(simulated)
    return (
        both / np.count_nonzero(observed | simulated),
        float(np.hypot(ax - bx, ay - by)),
        both / np.count_nonzero(observed),
    )


# Simulation


def _slot_seed(seed: int, hypothesis: Hypothesis, instant: int) -> int:
    """Independent of the vessel: common random numbers across candidates."""
    entropy = (seed, _FORWARD_STREAM, list(Shape).index(hypothesis.shape), hypothesis.bin_order,
               instant)
    return int(np.random.SeedSequence(entropy).generate_state(1, np.uint64)[0] >> 1)


def release_particles(
    clearance: Clearance,
    hypothesis: Hypothesis,
    observation_time: datetime,
    seed: int,
    should_cancel: Callable[[], bool] | None = None,
):
    """Final (lon, lat, weight) of surviving particles, and why the release could not run."""
    config = clearance.config
    total = config.forward.particles_per_hypothesis
    members = sample_members(config, seed, config.transport.members)
    member = np.arange(total) % len(members)
    # Contiguous blocks per release instant, so each instant carries every member.
    instant = np.arange(total) * len(hypothesis.releases) // total
    box = clearance.report.required_domain
    lons, lats, weights = [], [], []
    for index, release in enumerate(hypothesis.releases):
        chosen = np.flatnonzero(instant == index)
        if not chosen.size:
            continue
        if not (box.min_lon <= release.lon <= box.max_lon
                and box.min_lat <= release.lat <= box.max_lat):
            return None, "release position is outside the preflighted domain"
        lon = np.full(chosen.size, release.lon)
        lat = np.full(chosen.size, release.lat)
        weight = np.full(chosen.size, 1.0 / total)
        if release.time >= observation_time:  # released as observed: nothing to transport
            alive = sample(clearance.field, lon, lat, release.time).valid
        else:
            run = simulate(
                clearance, Particles(lon, lat, member[chosen], weight), members,
                release.time, observation_time, seed=_slot_seed(seed, hypothesis, index),
                should_cancel=should_cancel,
            )
            lon, lat, alive = run.last_lon, run.last_lat, run.alive[-1]
        lons.append(lon[alive])
        lats.append(lat[alive])
        weights.append(weight[alive])
    return (np.concatenate(lons), np.concatenate(lats), np.concatenate(weights)), None


def evaluate_hypothesis(
    clearance: Clearance,
    grid: Grid,
    observed: np.ndarray,
    hypothesis: Hypothesis,
    observation_time: datetime,
    seed: int,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[HypothesisResult, np.ndarray | None]:
    config = clearance.config
    count = config.forward.particles_per_hypothesis

    def result(status, reason=None, mask=None, survival=None, metrics=None, degraded=False):
        iou, error, coverage = metrics or (None, None, None)
        return HypothesisResult(
            hypothesis=hypothesis, status=status, reason=reason,
            particles=0 if status == Status.UNAVAILABLE else count, survival=survival, iou=iou,
            centroid_error_m=error, observed_coverage=coverage, degraded=degraded,
        ), mask

    if hypothesis.unavailable is not None:
        return result(Status.UNAVAILABLE, hypothesis.unavailable)
    survivors, problem = release_particles(
        clearance, hypothesis, observation_time, seed, should_cancel)
    if problem is not None:
        return result(Status.INVALID, problem)
    mask, survival = simulated_mask(grid, *survivors, config)
    degraded = survival < config.gates.survival_degraded_below - _EPS
    if survival < config.gates.survival_invalid_below - _EPS:
        return result(Status.INVALID, "particle loss", mask, survival, degraded=degraded)
    if not observed.any():
        return result(Status.INVALID, "empty observed mask", mask, survival, degraded=degraded)
    if not mask.any():
        return result(Status.INVALID, "empty simulated mask", mask, survival, degraded=degraded)
    return result(Status.VALID, mask=mask, survival=survival,
                  metrics=mask_metrics(grid, observed, mask), degraded=degraded)


def summarize_candidate(vessel_id: str, results: Sequence[HypothesisResult]) -> CandidateForward:
    valid = [r for r in results if r.status == Status.VALID]
    ious = [r.iou for r in valid]
    best = next((r for r in results if r.hypothesis.best), None)
    median = float(np.median(ious)) if ious else None
    return CandidateForward(
        vessel_id=vessel_id,
        hypotheses=tuple(results),
        scheduled=len(results),
        valid=len(valid),
        invalid=sum(r.status == Status.INVALID for r in results),
        unavailable=sum(r.status == Status.UNAVAILABLE for r in results),
        median_iou=median,
        best_iou=max(ious, default=None),
        min_iou=min(ious, default=None),
        evidence=ForwardEvidence(
            vessel_id=vessel_id,
            forward_median_iou=median,
            scheduled_hypotheses=len(results),
            valid_hypotheses=len(valid),
            best_hypothesis_valid=best is not None and best.status == Status.VALID,
            degraded=best is not None and best.degraded,
        ),
    )


def forward_consistency(
    ranking: PreliminaryRanking,
    vessels: Sequence[VesselEvidence],
    records: Sequence[AisRecord],
    field: ForcingField,
    slick: Polygon | MultiPolygon,
    observation_time: datetime,
    grid: Grid,
    config: ScientificConfig,
    seed: int,
    *,
    should_cancel: Callable[[], bool] | None = None,
) -> ForwardResult:
    """Test every shortlisted vessel and decide. `seed` is the backtrack's."""
    clearance = clear(field, slick, observation_time, config)
    observed = observed_mask(grid, slick)
    window = clearance.report.window_start, clearance.report.window_end
    evidence = {v.vessel_id: v for v in vessels}
    reports: dict[str, list[AisRecord]] = {}
    for record in records:
        reports.setdefault(record.vessel_id, []).append(record)

    candidates, masks, simulated = [], [], []
    for vessel_id in ranking.shortlist:
        results = []
        for hypothesis in plan_hypotheses(evidence[vessel_id], reports[vessel_id], window, config):
            outcome, mask = evaluate_hypothesis(
                clearance, grid, observed, hypothesis, observation_time, seed, should_cancel)
            results.append(outcome)
            if mask is not None:
                masks.append(mask)
                simulated.append((vessel_id, hypothesis.bin_order, hypothesis.shape.value))
        candidates.append(summarize_candidate(vessel_id, results))

    decision = decide(ranking, {c.vessel_id: c.evidence for c in candidates}, config)
    if decision is None:  # every shortlisted vessel was attempted, so a decision must exist
        raise RuntimeError("forward testing left the decision pending")
    return ForwardResult(
        grid, observed, tuple(masks), tuple(simulated), tuple(candidates), decision)
