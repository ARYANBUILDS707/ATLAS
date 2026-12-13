"""Bilinear space and linear time interpolation, and land checks. No extrapolation.

Support is every node with non-zero weight, so a query on a grid node or edge is judged only on the
nodes it uses. A point is land, or missing, if any supporting node is. Coverage edges are inclusive.
Because land is judged on nodes, a cell with any land corner counts as land in its interior.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum

import numpy as np

from atlas_science.forcing import VELOCITIES, native_cadence_s
from atlas_science.interfaces import BoolArray, FloatArray, ForcingField

MAX_GAP_FACTOR = 1.5  # intervals longer than this times the native cadence are unsupported
_SNAP = 1e-9  # as a fraction of a grid interval


class Reason(IntEnum):
    """Why a query is invalid. When several apply, the lowest non-zero value is reported."""

    OK = 0
    OUTSIDE_TIME = 1
    OUTSIDE_SPACE = 2
    TIME_GAP = 3
    LAND = 4
    MISSING = 5


@dataclass(frozen=True)
class Sample:
    u_current: FloatArray
    v_current: FloatArray
    u_wind: FloatArray
    v_wind: FloatArray
    valid: BoolArray
    reason: np.ndarray  # Reason values


def _locate(axis: np.ndarray, values: np.ndarray):
    """(lower index, weight of the upper node, inside coverage)."""
    index = np.clip(np.searchsorted(axis, values, "right") - 1, 0, len(axis) - 2)
    width = axis[index + 1] - axis[index]
    weight = (values - axis[index]) / width
    inside = (values >= axis[0] - _SNAP * width) & (values <= axis[-1] + _SNAP * width)
    weight = np.where(np.abs(weight) < _SNAP, 0.0, weight)
    weight = np.where(np.abs(weight - 1) < _SNAP, 1.0, weight)
    return index, np.clip(np.nan_to_num(weight), 0.0, 1.0), inside & np.isfinite(values)


def _corners(field: ForcingField, lon: np.ndarray, lat: np.ndarray):
    i, wy, inside_y = _locate(field.lats, lat)
    j, wx, inside_x = _locate(field.lons, lon)
    corners = [
        (i, j, (1 - wy) * (1 - wx)),
        (i, j + 1, (1 - wy) * wx),
        (i + 1, j, wy * (1 - wx)),
        (i + 1, j + 1, wy * wx),
    ]
    return corners, inside_x & inside_y


def water_at(field: ForcingField, lon, lat) -> tuple[BoolArray, BoolArray]:
    """(on water, inside coverage). Outside coverage is reported as not water."""
    lon, lat = np.broadcast_arrays(np.asarray(lon, float), np.asarray(lat, float))
    corners, inside = _corners(field, lon, lat)
    water = np.ones(lon.shape, bool)
    for i, j, weight in corners:
        water &= (weight == 0) | field.water_mask[i, j]
    return water & inside, inside


def sample(field: ForcingField, lon, lat, time) -> Sample:
    """Velocities at many positions. `time` is a UTC datetime or epoch seconds, scalar or array.

    Invalid queries give NaN and a reason; they are never filled with zero.
    """
    seconds = time.timestamp() if isinstance(time, datetime) else np.asarray(time, float)
    lon, lat, seconds = np.broadcast_arrays(
        np.asarray(lon, float), np.asarray(lat, float), seconds
    )
    times = np.array([t.timestamp() for t in field.times])
    k, wt, inside_time = _locate(times, seconds)
    corners, inside_space = _corners(field, lon, lat)

    totals = [np.zeros(lon.shape) for _ in VELOCITIES]
    water = np.ones(lon.shape, bool)
    present = np.ones(lon.shape, bool)
    for i, j, weight in corners:
        water &= (weight == 0) | field.water_mask[i, j]
        for step, time_weight in ((0, 1 - wt), (1, wt)):
            combined = weight * time_weight
            used = combined > 0
            for total, name in zip(totals, VELOCITIES, strict=True):
                value = getattr(field, name)[k + step, i, j]
                present &= ~(used & np.isnan(value))
                total += np.where(used, np.nan_to_num(value), 0.0) * combined

    gap = (times[k + 1] - times[k] > MAX_GAP_FACTOR * native_cadence_s(field)) & (wt > 0) & (wt < 1)
    reason = np.zeros(lon.shape, np.int8)
    for code, failed in (
        (Reason.MISSING, ~present),
        (Reason.LAND, ~water),
        (Reason.TIME_GAP, gap),
        (Reason.OUTSIDE_SPACE, ~inside_space),
        (Reason.OUTSIDE_TIME, ~inside_time),
    ):
        reason = np.where(failed, code, reason).astype(np.int8)
    valid = reason == Reason.OK
    values = {name: np.where(valid, total, np.nan) for name, total in
              zip(VELOCITIES, totals, strict=True)}
    return Sample(valid=valid, reason=reason, **values)


def crosses_land(field: ForcingField, lon0, lat0, lon1, lat1) -> tuple[BoolArray, BoolArray]:
    """(touches land, leaves coverage) for straight lon/lat segments.

    Each segment is cut at every grid line it crosses, and the cut points and the middle of every
    piece are tested. This is exact for the node-based land representation; the coastline itself is
    only as fine as the forcing grid.
    """
    ends = np.broadcast_arrays(*(np.atleast_1d(np.asarray(v, float)) for v in
                                 (lon0, lat0, lon1, lat1)))
    x0, y0, x1, y1 = ends
    cuts = [np.zeros((x0.size, 1)), np.ones((x0.size, 1))]
    for axis, start, end in ((field.lons, x0, x1), (field.lats, y0, y1)):
        low, high = np.minimum(start, end), np.maximum(start, end)
        first = np.searchsorted(axis, low, "right")
        count = np.maximum(np.searchsorted(axis, high, "left") - first, 0)
        if count.max(initial=0) == 0:
            continue
        offsets = np.arange(count.max())
        lines = axis[np.minimum(first[:, None] + offsets, len(axis) - 1)]
        span = (end - start)[:, None]
        fraction = (lines - start[:, None]) / np.where(span == 0, 1.0, span)
        cuts.append(np.where(offsets < count[:, None], fraction, 1.0))
    cuts = np.sort(np.concatenate(cuts, axis=1), axis=1)
    fractions = np.concatenate([cuts, (cuts[:, :-1] + cuts[:, 1:]) / 2], axis=1)
    lon = x0[:, None] + (x1 - x0)[:, None] * fractions
    lat = y0[:, None] + (y1 - y0)[:, None] * fractions
    water, inside = water_at(field, lon, lat)
    return (inside & ~water).any(axis=1), (~inside).any(axis=1)
