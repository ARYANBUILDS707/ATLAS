"""NetCDF surface forcing (V3 p5, p7). Only the listed conventions are normalized, each recorded.

Times are never re-sorted and missing velocities are never filled. NetCDF3 only; real-data adapters
must convert to the same contract.
"""

import io
import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import numpy as np
import xarray as xr
from pydantic import BaseModel, ConfigDict

from atlas_science.interfaces import Domain, ForcingField

VELOCITIES = ("u_current", "v_current", "u_wind", "v_wind")
DIMS = ("time", "lat", "lon")
UNIT_SPELLINGS = ("m/s", "m s-1", "m s**-1")
MAX_SURFACE_DEPTH_M = 1.0
MAX_VALUES = 50_000_000  # per variable
_TIME_UNITS = re.compile(
    r"^(seconds|minutes|hours|days) since (\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?)"
    r"(?: ?(?:Z|UTC|\+00:?00))?$"
)
_SECONDS = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400}
_CALENDARS = (None, "standard", "gregorian", "proleptic_gregorian")


class ForcingError(ValueError):
    """`reason` is a stable code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason, self.message = reason, message


class ForcingSummary(BaseModel):
    """Coverage and native resolution of a whole file."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    time_start: datetime
    time_end: datetime
    native_cadence_s: float
    max_interval_s: float
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float
    grid_spacing_lat_deg: float
    grid_spacing_lon_deg: float
    max_current_ms: float
    max_wind_ms: float
    missing_fraction: float
    land_fraction: float
    surface_depth_m: float
    includes_stokes_drift: bool | None  # None: not stated by the file
    includes_tides: bool | None
    normalizations: tuple[str, ...]


def _flag(value: object) -> bool | None:
    return {"true": True, "false": False}.get(str(value).lower())


def _times(variable: xr.DataArray) -> list[datetime]:
    match = _TIME_UNITS.match(str(variable.attrs.get("units", "")).strip())
    if not match:
        raise ForcingError("invalid_time", "time units must be '<unit> since <UTC date>'")
    if variable.attrs.get("calendar") not in _CALENDARS:
        raise ForcingError("invalid_time", "only the standard Gregorian calendar is supported")
    values = np.asarray(variable.values, dtype=float)
    if values.ndim != 1 or values.size < 2 or not np.isfinite(values).all():
        raise ForcingError("invalid_time", "need at least two finite timestamps")
    if not np.all(np.diff(values) > 0):
        raise ForcingError("invalid_time", "timestamps must be strictly increasing")
    origin = datetime.fromisoformat(match[2]).replace(tzinfo=UTC)
    return [origin + timedelta(seconds=float(v) * _SECONDS[match[1]]) for v in values]


def _axis(data: xr.Dataset, name: str, low: float, high: float) -> np.ndarray:
    values = np.asarray(data[name].values, dtype=float)
    if values.ndim != 1 or values.size < 2 or not np.isfinite(values).all():
        raise ForcingError("invalid_coordinates", f"{name} needs at least two finite values")
    if values.min() < low or values.max() > high:
        raise ForcingError("invalid_coordinates", f"{name} is out of range")
    return values


def _mask(variable: xr.DataArray, name: str) -> np.ndarray:
    values = np.asarray(variable.values)
    if not np.isin(values, (0, 1)).all():
        raise ForcingError("invalid_mask", f"{name} must contain only 0 and 1")
    return values.astype(bool)


def _ascending(values: np.ndarray) -> bool:
    return bool(np.all(np.diff(values) > 0))


class NetcdfForcingProvider:
    """Reads and validates one forcing file. `field` is the normalized whole file."""

    def __init__(self, content: bytes) -> None:
        if content[:3] != b"CDF" or content[3:4] not in (b"\x01", b"\x02"):
            raise ForcingError("unsupported_format", "a NetCDF3 file is required")
        try:
            with xr.open_dataset(io.BytesIO(content), engine="scipy", decode_times=False) as data:
                self.field = self._read(data)
        except ForcingError:
            raise
        except Exception as error:  # a malformed file can fail anywhere inside the reader
            raise ForcingError("unreadable", f"not a readable NetCDF file ({type(error).__name__})")

    @staticmethod
    def _read(data: xr.Dataset) -> ForcingField:
        required = {*VELOCITIES, "water_mask", "valid_mask", *DIMS}
        missing = sorted(required - set(data.variables))
        if missing:
            raise ForcingError("missing_variable", "missing: " + ", ".join(missing))
        for name in (*VELOCITIES, "valid_mask"):
            if data[name].dims != DIMS:
                raise ForcingError("invalid_dimensions", f"{name} must have dims {DIMS}")
        if data["water_mask"].dims != DIMS[1:]:
            raise ForcingError("invalid_dimensions", f"water_mask must have dims {DIMS[1:]}")
        if math.prod(data[VELOCITIES[0]].shape) > MAX_VALUES:
            raise ForcingError("too_large", "too many grid values")
        for name in VELOCITIES:
            if data[name].attrs.get("units") not in UNIT_SPELLINGS:
                raise ForcingError("invalid_units", f"{name} must be in m/s")
        attrs = data.attrs
        if str(attrs.get("time_zone", "UTC")) != "UTC":
            raise ForcingError("invalid_time", "time_zone must be UTC")
        if str(attrs.get("crs", "EPSG:4326")) != "EPSG:4326":
            raise ForcingError("invalid_coordinates", "coordinates must be WGS84")
        if "surface_depth_m" not in attrs:
            raise ForcingError("invalid_surface_layer", "surface_depth_m is required")
        depth = float(attrs["surface_depth_m"])
        if not 0 <= depth <= MAX_SURFACE_DEPTH_M:
            raise ForcingError("invalid_surface_layer", "only the surface layer (0-1 m) is usable")

        times = _times(data["time"])
        lats = _axis(data, "lat", -90, 90)
        lons = _axis(data, "lon", -180, 360)
        arrays = {name: np.array(data[name].values, dtype=float) for name in VELOCITIES}
        water = _mask(data["water_mask"], "water_mask")
        valid = _mask(data["valid_mask"], "valid_mask")
        normalizations: list[str] = []

        if _ascending(lats[::-1]):
            lats, water, valid = lats[::-1], water[::-1], valid[:, ::-1]
            arrays = {name: a[:, ::-1] for name, a in arrays.items()}
            normalizations.append("latitude reversed to ascending")
        if lons.max() > 180:
            lons = np.where(lons > 180, lons - 360, lons)
            normalizations.append("longitude converted from 0..360 to -180..180")
        if not (_ascending(lats) and _ascending(lons)):
            raise ForcingError("invalid_coordinates", "lat and lon must be strictly ascending")
        for name in VELOCITIES:
            if data[name].attrs["units"] != "m/s":
                normalizations.append(f"{name} unit spelling read as m/s")

        usable = valid & water[None]
        for name, array in arrays.items():
            if np.isinf(array).any() or np.isnan(array[usable]).any():
                raise ForcingError("inconsistent_mask", f"{name} is not finite where marked valid")
            arrays[name] = np.where(usable, array, np.nan)

        return ForcingField(
            times=tuple(times), lats=lats, lons=lons, water_mask=water, valid_mask=valid,
            provenance={
                "surface_depth_m": depth,
                "includes_stokes_drift": _flag(attrs.get("includes_stokes_drift")),
                "includes_tides": _flag(attrs.get("includes_tides")),
                "normalizations": tuple(normalizations),
            },
            **arrays,
        )

    def load(self, domain: Domain) -> ForcingField:
        """The part of the file around a domain, including the bracketing nodes and times."""
        f = self.field

        def span(axis, low, high):
            first = max(np.searchsorted(axis, low, "right") - 1, 0)
            last = min(np.searchsorted(axis, high, "left"), len(axis) - 1)
            return slice(int(first), int(last) + 1)

        seconds = np.array([t.timestamp() for t in f.times])
        t = span(seconds, domain.start.timestamp(), domain.end.timestamp())
        y = span(f.lats, domain.min_lat, domain.max_lat)
        x = span(f.lons, domain.min_lon, domain.max_lon)
        return ForcingField(
            times=f.times[t], lats=f.lats[y], lons=f.lons[x], water_mask=f.water_mask[y, x],
            valid_mask=f.valid_mask[t, y, x], provenance=f.provenance,
            **{name: getattr(f, name)[t, y, x] for name in VELOCITIES},
        )


def native_cadence_s(field: ForcingField) -> float:
    return float(np.median(np.diff([t.timestamp() for t in field.times])))


def max_speed(field: ForcingField, kind: str) -> float:
    """Largest node speed over valid water. Bilinear and linear interpolation cannot exceed it."""
    speed = np.hypot(getattr(field, f"u_{kind}"), getattr(field, f"v_{kind}"))
    return float(np.nanmax(speed)) if np.isfinite(speed).any() else 0.0


def summarize(field: ForcingField) -> ForcingSummary:
    intervals = np.diff([t.timestamp() for t in field.times])
    provenance: Mapping = field.provenance
    water = field.water_mask
    return ForcingSummary(
        time_start=field.times[0],
        time_end=field.times[-1],
        native_cadence_s=native_cadence_s(field),
        max_interval_s=float(intervals.max()),
        min_lon=float(field.lons[0]),
        min_lat=float(field.lats[0]),
        max_lon=float(field.lons[-1]),
        max_lat=float(field.lats[-1]),
        grid_spacing_lat_deg=float(np.diff(field.lats).max()),
        grid_spacing_lon_deg=float(np.diff(field.lons).max()),
        max_current_ms=max_speed(field, "current"),
        max_wind_ms=max_speed(field, "wind"),
        missing_fraction=float((~field.valid_mask[:, water]).mean()) if water.any() else 0.0,
        land_fraction=float((~water).mean()),
        **{key: provenance[key] for key in
           ("surface_depth_m", "includes_stokes_drift", "includes_tides", "normalizations")},
    )
