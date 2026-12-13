"""Surface-particle transport (V3 p8): signed midpoint integration with random spreading.

    v(x, t) = u_current(x, t) + windage * u_wind(x, t) + member_bias
    v0   = v(X, t)
    Xm   = X (+) dt * v0 / 2
    Xnew = X (+) [ dt * v(Xm, t + dt/2) + sqrt(2 K |dt|) Z ]

(+) is a constant-heading east/north update (coordinates.displace). Z is standard normal per
component; the midpoint has no noise. A negative dt integrates backward: the advection reverses but
the spreading term stays positive, so backward spreading is a search heuristic, not reversed
diffusion.

A particle is lost, permanently, if its start, midpoint or endpoint has no valid forcing, or either
movement segment leaves the grid or touches land. Lost particles keep their last valid position and
are never clipped, moved or given zero velocity.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum

import numpy as np

from atlas_science.coordinates import displace
from atlas_science.interfaces import (
    DriftModel,
    ForcingField,
    MemberEnsemble,
    Particles,
    StepResult,
)
from atlas_science.interpolation import Reason, crosses_land, sample
from atlas_science.preflight import Clearance
from atlas_science.uncertainty import noise_generator


class LossReason(IntEnum):
    NONE = 0
    OUTSIDE_TIME = Reason.OUTSIDE_TIME
    OUTSIDE_SPACE = Reason.OUTSIDE_SPACE
    TIME_GAP = Reason.TIME_GAP
    LAND = Reason.LAND
    MISSING = Reason.MISSING
    LAND_CROSSING = 6
    NON_FINITE = 7


class Cancelled(Exception):
    pass


def _forcing(field: ForcingField, lon, lat, time_s):
    result = sample(field, lon, lat, time_s)
    values = np.stack([result.u_current, result.v_current, result.u_wind, result.v_wind])
    return values, result.reason


def _drift(velocity, windage, bias_u, bias_v):
    cu, cv, wu, wv = velocity
    return cu + windage * wu + bias_u, cv + windage * wv + bias_v


def _record(reason, failed, code) -> None:
    """Keep the first reason found for each particle."""
    reason[failed & (reason == LossReason.NONE)] = code


class MidpointDriftModel:
    def step(
        self, forcing, lon, lat, velocity, time_s, dt_s, windage, bias_u, bias_v, diffusivity,
        normals,
    ) -> StepResult:
        reason = np.zeros(lon.shape, np.int8)

        def check_segment(end_lon, end_lat):
            usable = np.isfinite(end_lon) & np.isfinite(end_lat)
            _record(reason, ~usable, LossReason.NON_FINITE)
            land, outside = crosses_land(
                forcing, lon, lat, np.where(usable, end_lon, lon), np.where(usable, end_lat, lat)
            )
            _record(reason, outside, LossReason.OUTSIDE_SPACE)
            _record(reason, land, LossReason.LAND_CROSSING)

        def check_point(point_lon, point_lat, at_s):
            values = np.full((4, lon.size), np.nan)
            alive = reason == LossReason.NONE
            if alive.any():
                sampled, why = _forcing(forcing, point_lon[alive], point_lat[alive], at_s)
                values[:, alive] = sampled
                codes = np.zeros(lon.shape, np.int8)
                codes[alive] = why
                reason[alive] = codes[alive]
            return values

        u0, v0 = _drift(velocity, windage, bias_u, bias_v)
        mid_lon, mid_lat = displace(lon, lat, dt_s * u0 / 2, dt_s * v0 / 2)
        check_segment(mid_lon, mid_lat)
        um, vm = _drift(
            check_point(mid_lon, mid_lat, time_s + dt_s / 2), windage, bias_u, bias_v
        )

        spread = np.sqrt(2 * diffusivity * abs(dt_s))
        east = np.nan_to_num(dt_s * um + spread * normals[0])
        north = np.nan_to_num(dt_s * vm + spread * normals[1])
        end_lon, end_lat = displace(lon, lat, east, north)
        check_segment(end_lon, end_lat)
        new_velocity = check_point(end_lon, end_lat, time_s + dt_s)
        return StepResult(end_lon, end_lat, reason, new_velocity)


@dataclass(frozen=True)
class TransportResult:
    """Times are in integration order (decreasing for a backward run). lon, lat and alive are
    (time, particle); positions are NaN once a particle is lost. last_lon/last_lat hold each
    particle's last valid position, and lost_at_s the UTC epoch seconds at the end of the step in
    which it was lost (NaN for survivors).
    """

    times: tuple[datetime, ...]
    lon: np.ndarray
    lat: np.ndarray
    alive: np.ndarray
    last_lon: np.ndarray
    last_lat: np.ndarray
    reason: np.ndarray
    lost_at_s: np.ndarray
    member: np.ndarray
    weight: np.ndarray
    members: MemberEnsemble
    seed: int
    dt_s: float

    @property
    def survival(self) -> np.ndarray:
        """Surviving fraction of the original weight at each time."""
        return (self.alive * self.weight).sum(axis=1) / self.weight.sum()

    @property
    def member_survival(self) -> np.ndarray:
        """(time, member) surviving fraction of each member's original weight."""
        totals = np.bincount(self.member, self.weight, len(self.members))
        kept = np.stack([
            np.bincount(self.member, self.weight * alive, len(self.members))
            for alive in self.alive
        ])
        return kept / np.where(totals > 0, totals, np.nan)

    @property
    def lost_weight(self) -> dict[LossReason, np.ndarray]:
        """For each loss reason that occurred, the lost weight per member."""
        return {
            LossReason(code): np.bincount(
                self.member, self.weight * (self.reason == code), len(self.members)
            )
            for code in np.unique(self.reason[self.reason != LossReason.NONE])
        }


def _check_inputs(
    clearance: Clearance, particles: Particles, members: MemberEnsemble, start, end
) -> None:
    report, transport = clearance.report, clearance.config.transport
    if not report.passed or report.config_hash != clearance.config.sha256():
        raise ValueError("a passing preflight of this configuration is required")
    for moment in (start, end):
        if moment.tzinfo is None:
            raise ValueError("start and end must be timezone-aware")
        if not report.window_start <= moment <= report.window_end:
            raise ValueError("outside the preflighted time window")
    if start == end:
        raise ValueError("start and end must differ")

    lon, lat, member, weight = (
        np.asarray(v) for v in
        (particles.lon, particles.lat, particles.member, particles.weight)
    )
    if not (lon.ndim == 1 and lon.size and lon.shape == lat.shape == member.shape == weight.shape):
        raise ValueError("particle arrays must be non-empty and of equal length")
    box = report.required_domain
    if not np.all(
        (lon >= box.min_lon) & (lon <= box.max_lon) & (lat >= box.min_lat) & (lat <= box.max_lat)
    ):
        raise ValueError("a starting position is outside the preflighted domain")
    if not np.issubdtype(member.dtype, np.integer) or member.min() < 0 or (
        member.max() >= len(members)
    ):
        raise ValueError("particle member index is out of range")
    if not (np.isfinite(weight).all() and (weight >= 0).all() and weight.sum() > 0):
        raise ValueError("weights must be finite, non-negative and not all zero")

    values = (members.windage, members.bias_u, members.bias_v, members.diffusivity_m2_s)
    if not all(np.isfinite(v).all() and len(v) == len(members) for v in values):
        raise ValueError("member parameters must be finite")
    bound = transport.current_bias_bound_ms + 1e-12
    if not (
        np.all((members.windage >= 0) & (members.windage <= transport.windage_max))
        and np.all(np.abs(members.bias_u) <= bound)
        and np.all(np.abs(members.bias_v) <= bound)
        and np.all((members.diffusivity_m2_s >= 0)
                   & (members.diffusivity_m2_s <= transport.diffusivity_max_m2_s))
    ):
        raise ValueError("member parameters exceed what the preflight assumed")


def simulate(
    clearance: Clearance,
    particles: Particles,
    members: MemberEnsemble,
    start: datetime,
    end: datetime,
    *,
    seed: int,
    should_cancel: Callable[[], bool] | None = None,
    model: DriftModel | None = None,
) -> TransportResult:
    """Transport particles from `start` to `end`, saving every step.

    The step size is the configuration's; its sign follows start and end, and the last step is
    shortened so that the run finishes exactly at `end`.
    """
    _check_inputs(clearance, particles, members, start, end)
    model = model or MidpointDriftModel()
    field = clearance.field
    step = clearance.config.transport.integration_step_s
    span = (end - start).total_seconds()
    count = math.ceil(abs(span) / step - 1e-9)
    offsets = [math.copysign(step * k, span) for k in range(count)] + [span]
    seconds = [start.timestamp() + offset for offset in offsets]

    lon = np.array(particles.lon, float)
    lat = np.array(particles.lat, float)
    member = np.array(particles.member, np.intp)
    weight = np.array(particles.weight, float)
    n = lon.size
    groups = [np.flatnonzero(member == m) for m in range(len(members))]
    generators = [noise_generator(seed, m) for m in range(len(members))]

    velocity, reason = _forcing(field, lon, lat, seconds[0])
    reason = reason.astype(np.int8)
    alive = reason == LossReason.NONE
    lost_s = np.where(alive, np.nan, seconds[0])
    track_lon = np.full((count + 1, n), np.nan)
    track_lat = np.full((count + 1, n), np.nan)
    track_alive = np.zeros((count + 1, n), bool)

    def save(index: int) -> None:
        track_alive[index] = alive
        track_lon[index] = np.where(alive, lon, np.nan)
        track_lat[index] = np.where(alive, lat, np.nan)

    save(0)
    normals = np.empty((2, n))
    for k in range(count):
        if should_cancel is not None and should_cancel():
            raise Cancelled
        # Drawn for every particle, lost or not, so losses never shift other particles' noise.
        for group, generator in zip(groups, generators, strict=True):
            normals[:, group] = generator.standard_normal((2, group.size))
        index = np.flatnonzero(alive)
        if index.size:
            m = member[index]
            result = model.step(
                field, lon[index], lat[index], velocity[:, index], seconds[k],
                seconds[k + 1] - seconds[k], members.windage[m], members.bias_u[m],
                members.bias_v[m], members.diffusivity_m2_s[m], normals[:, index],
            )
            kept = result.reason == LossReason.NONE
            lost = index[~kept]
            reason[lost], alive[lost], lost_s[lost] = result.reason[~kept], False, seconds[k + 1]
            moved = index[kept]
            lon[moved], lat[moved] = result.lon[kept], result.lat[kept]
            velocity[:, moved] = result.velocity[:, kept]
        save(k + 1)

    return TransportResult(
        times=tuple(datetime.fromtimestamp(s, UTC) for s in seconds),
        lon=track_lon,
        lat=track_lat,
        alive=track_alive,
        last_lon=lon,
        last_lat=lat,
        reason=reason,
        lost_at_s=lost_s,
        member=member,
        weight=weight,
        members=members,
        seed=seed,
        dt_s=math.copysign(step, span),
    )
