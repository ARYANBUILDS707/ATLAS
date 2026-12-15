"""Mandatory environmental coverage preflight (V3 p7, AC02).

    D        = V_bound * T + m_interp + m_stoch
    V_bound  = max|current| + alpha_max * max|wind| + sqrt(2) * bias_bound
    m_interp = cells * largest native grid spacing (metres)
    m_stoch  = k * sqrt(2 * K_max * T)

`bias_bound` is per axis, hence sqrt(2) for its magnitude. m_stoch is a planning envelope, not
containment: with k = 5 a random walk ends beyond it with probability exp(-12.5), and actual exits
are still to be tracked by the transport engine. Nothing is truncated or filled here.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict
from shapely.geometry import MultiPolygon, Polygon

from atlas_science.config import ScientificConfig
from atlas_science.coordinates import LocalFrame
from atlas_science.forcing import max_speed, native_cadence_s
from atlas_science.geometry import MAX_ABS_LATITUDE
from atlas_science.interfaces import ForcingField
from atlas_science.interpolation import MAX_GAP_FACTOR

MAX_CADENCE_S = 6 * 3600  # provisional: coarser products (daily means) are refused
_METRES_PER_DEGREE = 111_320.0
_QUAD_SEGMENTS = 64


class Failure(StrEnum):
    TIME_COVERAGE = "TIME_COVERAGE"
    TIME_GAP = "TIME_GAP"
    CADENCE_TOO_COARSE = "CADENCE_TOO_COARSE"
    SPATIAL_COVERAGE = "SPATIAL_COVERAGE"
    MISSING_DATA = "MISSING_DATA"
    SLICK_ON_LAND = "SLICK_ON_LAND"
    UNSUPPORTED_DOMAIN = "UNSUPPORTED_DOMAIN"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Finding(_Frozen):
    code: Failure
    message: str


class Box(_Frozen):
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float


class PreflightReport(_Frozen):
    passed: bool
    failures: tuple[Finding, ...]
    config_hash: str
    horizon_hours: float
    window_start: datetime
    window_end: datetime
    max_current_ms: float
    max_wind_ms: float
    bias_magnitude_ms: float
    v_bound_ms: float
    drift_distance_m: float
    interpolation_margin_m: float
    stochastic_margin_m: float
    buffer_m: float
    required_domain: Box
    covered_domain: Box
    native_cadence_s: float
    land_fraction_in_domain: float


def _buffer(geometry, distance_m: float):
    """The full geometry grown by at least `distance_m`, in lon/lat."""
    centre = geometry.centroid
    frame = LocalFrame(centre.x, centre.y)
    dense = shapely.segmentize(geometry, 0.01)  # keep long lon/lat edges straight
    projected = shapely.transform(dense, frame.to_metres, interleaved=False)
    # A polygonal buffer cuts inside the true circle; enlarge the radius to compensate.
    radius = distance_m / math.cos(math.pi / (4 * _QUAD_SEGMENTS))
    grown = projected.buffer(radius, quad_segs=_QUAD_SEGMENTS)
    return shapely.transform(grown, frame.to_degrees, interleaved=False)


def _region_nodes(field: ForcingField, region) -> np.ndarray:
    """(lat, lon) mask of the corners of every grid cell that intersects the region."""
    lon0, lat0 = np.meshgrid(field.lons[:-1], field.lats[:-1])
    lon1, lat1 = np.meshgrid(field.lons[1:], field.lats[1:])
    shapely.prepare(region)
    hit = shapely.intersects(region, shapely.box(lon0, lat0, lon1, lat1))
    nodes = np.zeros(field.water_mask.shape, bool)
    for di in (0, 1):
        for dj in (0, 1):
            nodes[di : di + hit.shape[0], dj : dj + hit.shape[1]] |= hit
    return nodes


def preflight(
    field: ForcingField,
    slick: Polygon | MultiPolygon,
    observation_time: datetime,
    config: ScientificConfig,
) -> PreflightReport:
    """Can this forcing support a backtrack of the whole slick over the configured horizon?"""
    hours = config.transport.horizon_hours
    return _check(field, slick, observation_time - timedelta(hours=hours), observation_time,
                  hours, config)


def forecast_preflight(
    field: ForcingField,
    slick: Polygon | MultiPolygon,
    observation_time: datetime,
    config: ScientificConfig,
    hours: float,
) -> PreflightReport:
    """The same checks for drift from the observation forward (M3.3). Nothing is extrapolated."""
    return _check(field, slick, observation_time, observation_time + timedelta(hours=hours),
                  hours, config)


def _check(
    field: ForcingField,
    slick: Polygon | MultiPolygon,
    start: datetime,
    end: datetime,
    hours: float,
    config: ScientificConfig,
) -> PreflightReport:
    transport = config.transport
    horizon_s = hours * 3600
    failures: list[Finding] = []

    def fail(code: Failure, message: str) -> None:
        failures.append(Finding(code=code, message=message))

    cadence = native_cadence_s(field)
    if cadence > MAX_CADENCE_S:
        fail(Failure.CADENCE_TOO_COARSE, f"native cadence {cadence / 3600:g} h exceeds 6 h")
    seconds = np.array([t.timestamp() for t in field.times])
    first, last = start.timestamp(), end.timestamp()
    if seconds[0] > first or seconds[-1] < last:
        fail(Failure.TIME_COVERAGE,
             f"forcing covers {field.times[0].isoformat()} to {field.times[-1].isoformat()}; "
             f"{start.isoformat()} to {end.isoformat()} is required")
    in_window = (seconds[1:] > first) & (seconds[:-1] < last)
    if np.any(np.diff(seconds)[in_window] > MAX_GAP_FACTOR * cadence):
        fail(Failure.TIME_GAP, "an interval in the window exceeds 1.5 times the native cadence")

    current, wind = max_speed(field, "current"), max_speed(field, "wind")
    bias = math.sqrt(2) * transport.current_bias_bound_ms
    v_bound = current + transport.windage_max * wind + bias
    drift = v_bound * horizon_s
    stochastic = transport.stochastic_margin_sigmas * math.sqrt(
        2 * transport.diffusivity_max_m2_s * horizon_s
    )
    centre_lat = slick.centroid.y
    interpolation = transport.interpolation_margin_cells * _METRES_PER_DEGREE * max(
        float(np.diff(field.lats).max()),
        float(np.diff(field.lons).max()) * math.cos(math.radians(centre_lat)),
    )
    distance = drift + interpolation + stochastic

    region = _buffer(slick, distance)
    min_lon, min_lat, max_lon, max_lat = region.bounds
    required = Box(min_lon=min_lon, min_lat=min_lat, max_lon=max_lon, max_lat=max_lat)
    covered = Box(min_lon=field.lons[0], min_lat=field.lats[0],
                  max_lon=field.lons[-1], max_lat=field.lats[-1])
    if max(abs(min_lat), abs(max_lat)) > MAX_ABS_LATITUDE or max_lon - min_lon > 180:
        fail(Failure.UNSUPPORTED_DOMAIN, "the buffered domain reaches a pole or the antimeridian")
    if (min_lon < covered.min_lon or max_lon > covered.max_lon
            or min_lat < covered.min_lat or max_lat > covered.max_lat):
        fail(Failure.SPATIAL_COVERAGE,
             f"the slick buffered by {distance / 1000:.1f} km is not inside the forcing grid")

    nodes = _region_nodes(field, region)
    water = nodes & field.water_mask
    k0 = max(int(np.searchsorted(seconds, first, "right")) - 1, 0)
    k1 = min(int(np.searchsorted(seconds, last, "left")), len(seconds) - 1)
    missing = ~field.valid_mask[k0 : k1 + 1][:, water]
    if missing.any():
        fail(Failure.MISSING_DATA,
             f"{int(missing.sum())} water values in the required domain and window are missing")
    elif not water.any():
        fail(Failure.MISSING_DATA, "no forcing water nodes in the required domain")
    if (_region_nodes(field, slick) & ~field.water_mask).any():
        fail(Failure.SLICK_ON_LAND, "the slick touches a grid cell with land")

    return PreflightReport(
        passed=not failures,
        failures=tuple(failures),
        config_hash=config.sha256(),
        horizon_hours=hours,
        window_start=start,
        window_end=end,
        max_current_ms=current,
        max_wind_ms=wind,
        bias_magnitude_ms=bias,
        v_bound_ms=v_bound,
        drift_distance_m=drift,
        interpolation_margin_m=interpolation,
        stochastic_margin_m=stochastic,
        buffer_m=distance,
        required_domain=required,
        covered_domain=covered,
        native_cadence_s=cadence,
        land_fraction_in_domain=float((nodes & ~field.water_mask).sum() / max(nodes.sum(), 1)),
    )


class PreflightFailed(Exception):
    def __init__(self, report: PreflightReport) -> None:
        super().__init__(", ".join(finding.code for finding in report.failures))
        self.report = report


@dataclass(frozen=True)
class Clearance:
    """Permission to transport: this forcing, this configuration, inside the checked window."""

    field: ForcingField
    config: ScientificConfig
    report: PreflightReport


def clear(
    field: ForcingField,
    slick: Polygon | MultiPolygon,
    observation_time: datetime,
    config: ScientificConfig,
) -> Clearance:
    report = preflight(field, slick, observation_time, config)
    if not report.passed:
        raise PreflightFailed(report)
    return Clearance(field, config, report)
