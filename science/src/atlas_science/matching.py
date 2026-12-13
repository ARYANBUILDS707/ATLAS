"""Joint space-time matching of vessel tracks to origin surfaces (V3 p10).

At each internal origin time a vessel position is an exact report, or a WGS84 geodesic
interpolation between reports at most `max_gap_minutes` apart with implied speed within the cap,
or unavailable. Nothing is extrapolated.

Compatibility f: each grid cell of H is split into SUBCELLS x SUBCELLS sub-cells; H is averaged over
the sub-cells whose centres lie within the tolerance radius; f is that average at the vessel's
sub-cell divided by its maximum over the whole slice. Numerator and denominator use the same
operator, so f is in [0, 1]. Mass off the grid is zero. f = 0 is a value; an unavailable position or
an invalid slice gives None. f is a compatibility index, not a probability.

Anomalies are context and never change f. A reporting gap is missing data, not evidence of intent.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import StrEnum

import numpy as np
from pydantic import BaseModel, ConfigDict
from pyproj import Geod
from scipy import ndimage

from atlas_science.config import ScientificConfig
from atlas_science.density import Grid, OriginDensity, Quality
from atlas_science.interfaces import AisRecord

SUBCELLS = 5  # 200 m sub-cells on a 1 km grid
LOCAL_WINDOW_S = 30 * 60.0  # V3 p10
# Provisional context thresholds; V3 does not define an abrupt course change.
COURSE_CHANGE_DEG = 45.0
COURSE_LEG_MAX_S = 600.0
COURSE_MIN_KNOTS = 3.0

_KNOT_MS = 1852.0 / 3600.0
_GEOD = Geod(ellps="WGS84")


class PositionStatus(StrEnum):
    OBSERVED = "OBSERVED"
    INTERPOLATED = "INTERPOLATED"
    UNAVAILABLE = "UNAVAILABLE"


class Unavailable(StrEnum):
    NO_BRACKET = "NO_BRACKET"
    GAP = "GAP"
    SPEED = "SPEED"


class FitState(StrEnum):
    VALUE = "VALUE"
    NO_POSITION = "NO_POSITION"
    NO_ORIGIN_SUPPORT = "NO_ORIGIN_SUPPORT"


class AnomalyType(StrEnum):
    REPORTING_GAP = "REPORTING_GAP"
    IMPLAUSIBLE_SPEED = "IMPLAUSIBLE_SPEED"
    COURSE_CHANGE = "COURSE_CHANGE"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Sample(_Frozen):
    time: datetime
    status: PositionStatus
    unavailable: Unavailable | None
    lon: float | None
    lat: float | None
    evidence: tuple[str, ...]  # IDs of the report(s) used
    fit: float | None
    fit_state: FitState
    degraded_origin: bool


class Interval(_Frozen):
    start: datetime
    end: datetime
    reason: Unavailable


class Anomaly(_Frozen):
    type: AnomalyType
    start: datetime
    end: datetime
    value: float  # minutes, knots or degrees
    other_vessels_reporting: int | None = None
    evidence: tuple[str, ...]


class Coverage(_Frozen):
    total_bins: int
    eligible_bins: int  # usable origin slices
    observed_bins: int
    interpolated_bins: int
    global_coverage: float  # bins with a position / total bins
    local_eligible_bins: int | None
    local_coverage: float | None  # around the best time, over eligible bins only
    missing: tuple[Interval, ...]


class VesselEvidence(_Frozen):
    vessel_id: str
    samples: tuple[Sample, ...]  # ascending time
    best_time: datetime | None  # earliest time of the largest non-zero fit
    best_fit: float | None
    coverage: Coverage
    anomalies: tuple[Anomaly, ...]


def _disk(radius_m: float, sub_m: float) -> np.ndarray:
    reach = int(radius_m // sub_m)
    offsets = np.arange(-reach, reach + 1)
    inside = np.add.outer(offsets**2, offsets**2) * sub_m**2 <= radius_m**2 + 1e-6
    return inside / inside.sum()


def disk_compatibility(
    grid: Grid, density: np.ndarray, x: np.ndarray, y: np.ndarray, radius_m: float
) -> np.ndarray:
    """f in [0, 1] for projected positions against one valid slice."""
    kernel = _disk(radius_m, grid.cell_m / SUBCELLS)
    pad = kernel.shape[0] // 2
    rows, columns = np.nonzero(density > 0)
    r0, r1, c0, c1 = rows.min(), rows.max() + 1, columns.min(), columns.max() + 1
    fine = np.repeat(np.repeat(density[r0:r1, c0:c1], SUBCELLS, 0), SUBCELLS, 1)
    smoothed = ndimage.convolve(np.pad(fine, pad), kernel, mode="constant")
    peak = smoothed.max()

    sub = grid.cell_m / SUBCELLS
    column = np.floor((x - (grid.x0 + c0 * grid.cell_m)) / sub).astype(np.intp) + pad
    row = np.floor((y - (grid.y0 + r0 * grid.cell_m)) / sub).astype(np.intp) + pad
    inside = (row >= 0) & (row < smoothed.shape[0]) & (column >= 0) & (column < smoothed.shape[1])
    values = np.zeros(np.shape(x))
    values[inside] = smoothed[row[inside], column[inside]]
    values[values < peak * 1e-9] = 0.0  # convolution residue
    return np.clip(values / peak, 0.0, 1.0)


class _Track:
    def __init__(self, records: Sequence[AisRecord]) -> None:
        ordered = sorted(records, key=lambda r: r.observed_at)
        self.ids = [r.point_id for r in ordered]
        self.t = np.array([r.observed_at.timestamp() for r in ordered])
        self.lon = np.array([r.lon for r in ordered], float)
        self.lat = np.array([r.lat for r in ordered], float)
        if np.any(np.diff(self.t) <= 0):
            raise ValueError("a track needs one accepted report per instant")
        if len(ordered) > 1:
            azimuth, _, distance = _GEOD.inv(
                self.lon[:-1], self.lat[:-1], self.lon[1:], self.lat[1:]
            )
        else:
            azimuth = distance = np.empty(0)
        self.azimuth, self.distance = np.asarray(azimuth), np.asarray(distance)
        self.step = np.diff(self.t)
        self.speed_knots = self.distance / np.where(self.step > 0, self.step, 1) / _KNOT_MS


def _positions(track: _Track, times: np.ndarray, max_gap_s: float, max_knots: float):
    """(status, reason, lon, lat, lower index, upper index) for every query time."""
    n = track.t.size
    upper = np.searchsorted(track.t, times - 1e-6)
    exact = (upper < n) & (np.abs(track.t[np.minimum(upper, n - 1)] - times) <= 1e-6)
    lower = upper - 1
    bracketed = ~exact & (lower >= 0) & (upper < n)
    a = np.clip(lower, 0, max(n - 2, 0))
    reason = np.full(times.size, None, object)
    reason[~exact & ~bracketed] = Unavailable.NO_BRACKET
    interpolated = bracketed.copy()
    if bracketed.any():
        gap = bracketed & (track.step[a] > max_gap_s)
        fast = bracketed & ~gap & (track.speed_knots[a] > max_knots)
        reason[gap], reason[fast] = Unavailable.GAP, Unavailable.SPEED
        interpolated = bracketed & ~gap & ~fast

    lon, lat = np.full(times.size, np.nan), np.full(times.size, np.nan)
    lon[exact], lat[exact] = track.lon[upper[exact]], track.lat[upper[exact]]
    if interpolated.any():
        i = a[interpolated]
        fraction = (times[interpolated] - track.t[i]) / track.step[i]
        moved_lon, moved_lat, _ = _GEOD.fwd(
            track.lon[i], track.lat[i], track.azimuth[i], track.distance[i] * fraction
        )
        lon[interpolated], lat[interpolated] = moved_lon, moved_lat
    status = np.full(times.size, PositionStatus.UNAVAILABLE, object)
    status[exact], status[interpolated] = PositionStatus.OBSERVED, PositionStatus.INTERPOLATED
    return status, reason, lon, lat, np.where(exact, upper, a), np.where(exact, upper, a + 1)


def positions_at(
    records: Sequence[AisRecord], seconds: np.ndarray, config: ScientificConfig
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(status, lon, lat) of one vessel at arbitrary UTC epoch seconds, under the matching rules."""
    status, _, lon, lat, _, _ = _positions(
        _Track(records), np.asarray(seconds, float),
        config.matching.max_gap_minutes * 60, config.matching.max_speed_knots,
    )
    return status, lon, lat


def _anomalies(
    track: _Track, stamp, max_gap_s: float, max_knots: float, others: list[np.ndarray]
) -> list[Anomaly]:
    found = []
    for i, step in enumerate(track.step):
        span = {"start": stamp(track.t[i]), "end": stamp(track.t[i + 1]),
                "evidence": (track.ids[i], track.ids[i + 1])}
        if step > max_gap_s:
            reporting = sum(
                bool(np.any((t > track.t[i]) & (t < track.t[i + 1]))) for t in others
            )
            found.append(Anomaly(type=AnomalyType.REPORTING_GAP, value=step / 60,
                                 other_vessels_reporting=reporting, **span))
        if track.speed_knots[i] > max_knots:
            found.append(Anomaly(type=AnomalyType.IMPLAUSIBLE_SPEED,
                                 value=float(track.speed_knots[i]), **span))
    steady = (track.step <= COURSE_LEG_MAX_S) & (track.speed_knots >= COURSE_MIN_KNOTS) & (
        track.speed_knots <= max_knots
    )
    turn = np.abs((np.diff(track.azimuth) + 180) % 360 - 180)
    for i in np.flatnonzero((turn >= COURSE_CHANGE_DEG) & steady[:-1] & steady[1:]):
        found.append(Anomaly(
            type=AnomalyType.COURSE_CHANGE, start=stamp(track.t[i]), end=stamp(track.t[i + 2]),
            value=float(turn[i]), evidence=tuple(track.ids[i : i + 3]),
        ))
    return found


def matching_indices(times: Sequence[datetime], interval_s: float) -> list[int]:
    """Origin slices used for matching, in ascending time order."""
    observed = max(times)
    step = abs((times[1] - times[0]).total_seconds())
    ratio = interval_s / step
    if ratio < 1 or abs(ratio - round(ratio)) > 1e-9:
        raise ValueError("the matching interval must be a whole multiple of the transport step")
    chosen = [
        i for i, t in enumerate(times)
        if abs((observed - t).total_seconds() / interval_s
               - round((observed - t).total_seconds() / interval_s)) < 1e-9
    ]
    return sorted(chosen, key=lambda i: times[i])


def correlate(
    times: Sequence[datetime],
    density: OriginDensity,
    records: Sequence[AisRecord],
    config: ScientificConfig,
) -> tuple[VesselEvidence, ...]:
    """Evidence for every vessel with accepted reports, ordered by vessel ID."""
    matching = config.matching
    max_gap_s, max_knots = matching.max_gap_minutes * 60, matching.max_speed_knots
    indices = matching_indices(times, matching.interval_s)
    stamps = [times[i] for i in indices]
    seconds = np.array([t.timestamp() for t in stamps])
    eligible = density.quality[indices] != Quality.INVALID
    degraded = density.quality[indices] == Quality.DEGRADED

    grouped: dict[str, list[AisRecord]] = {}
    for record in records:
        grouped.setdefault(record.vessel_id, []).append(record)
    tracks = {vessel: _Track(grouped[vessel]) for vessel in sorted(grouped)}

    def stamp(value: float) -> datetime:
        return stamps[0] + timedelta(seconds=float(value) - seconds[0])

    positions = {
        vessel: _positions(track, seconds, max_gap_s, max_knots)
        for vessel, track in tracks.items()
    }
    fits = {vessel: np.full(seconds.size, np.nan) for vessel in tracks}
    transformer = density.grid.transformer()
    if tracks:
        lon = np.stack([positions[v][2] for v in tracks])
        lat = np.stack([positions[v][3] for v in tracks])
        known = np.isfinite(lon)
        x, y = np.full(lon.shape, np.nan), np.full(lat.shape, np.nan)
        x[known], y[known] = transformer.transform(lon[known], lat[known])
        for k, index in enumerate(indices):  # one convolution per slice, for all vessels
            here = known[:, k]
            if not eligible[k] or not here.any():
                continue
            values = disk_compatibility(
                density.grid, density.density[index], x[here, k], y[here, k],
                matching.tolerance_radius_m,
            )
            for row, value in zip(np.flatnonzero(here), values, strict=True):
                fits[list(tracks)[row]][k] = value

    evidence = []
    for vessel, track in tracks.items():
        status, reason, lon, lat, lower, upper = positions[vessel]
        fit = fits[vessel]
        available = status != PositionStatus.UNAVAILABLE
        samples = tuple(
            Sample(
                time=stamps[k],
                status=status[k],
                unavailable=reason[k],
                lon=float(lon[k]) if available[k] else None,
                lat=float(lat[k]) if available[k] else None,
                evidence=() if not available[k] else tuple(dict.fromkeys(
                    (track.ids[lower[k]], track.ids[upper[k]]))),
                fit=float(fit[k]) if np.isfinite(fit[k]) else None,
                fit_state=(FitState.NO_ORIGIN_SUPPORT if not eligible[k]
                           else FitState.VALUE if available[k] else FitState.NO_POSITION),
                degraded_origin=bool(degraded[k]),
            )
            for k in range(seconds.size)
        )
        best = int(np.nanargmax(fit)) if np.any(fit > 0) else None
        local_total = local_share = None
        if best is not None:
            near = eligible & (np.abs(seconds - seconds[best]) <= LOCAL_WINDOW_S + 1e-6)
            local_total = int(near.sum())
            local_share = float((near & available).sum() / local_total)
        missing: list[Interval] = []
        for k in np.flatnonzero(~available):
            if missing and k and not available[k - 1] and missing[-1].reason == reason[k]:
                missing[-1] = missing[-1].model_copy(update={"end": stamps[k]})
            else:
                missing.append(Interval(start=stamps[k], end=stamps[k], reason=reason[k]))
        others = [t.t for name, t in tracks.items() if name != vessel]
        evidence.append(VesselEvidence(
            vessel_id=vessel,
            samples=samples,
            best_time=None if best is None else stamps[best],
            best_fit=None if best is None else float(fit[best]),
            coverage=Coverage(
                total_bins=seconds.size,
                eligible_bins=int(eligible.sum()),
                observed_bins=int((status == PositionStatus.OBSERVED).sum()),
                interpolated_bins=int((status == PositionStatus.INTERPOLATED).sum()),
                global_coverage=float(available.mean()),
                local_eligible_bins=local_total,
                local_coverage=local_share,
                missing=tuple(missing),
            ),
            anomalies=tuple(_anomalies(track, stamp, max_gap_s, max_knots, others)),
        ))
    return tuple(evidence)
