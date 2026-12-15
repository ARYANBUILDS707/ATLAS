"""Normalize real provider files to the ATLAS input contracts.

Local files only: nothing is downloaded and no credential is handled. The caller states provider,
product ID and licence at upload. Every change to the data is returned as a transform note.

- ERA5 single levels (10 m wind): `u10`, `v10`; dims `valid_time` or `time`, `latitude`,
  `longitude`.
- Copernicus Marine physics (surface currents): `uo`, `vo`; dims `time`, `depth`, `latitude`,
  `longitude`.
- MarineCadastre-style AIS CSV: `MMSI`, `BaseDateTime` (UTC), `LAT`, `LON`, `SOG`, `COG`.

Currents are never filled or extrapolated. Current data coarser than 6 h (for example daily means)
is refused: interpolating it to hours would invent detail. Stokes drift is not included.
"""

import csv
import io
import os
import tempfile
from dataclasses import dataclass

import numpy as np
import xarray as xr
from scipy.interpolate import RegularGridInterpolator

from atlas_science.forcing import MAX_SURFACE_DEPTH_M, MAX_VALUES, ForcingError

MAX_CURRENT_CADENCE_S = 6 * 3600
_SPEED_UNITS = ("m/s", "m s-1", "m s**-1")
_EPOCH = np.datetime64("1970-01-01T00:00:00")


@dataclass(frozen=True)
class Normalized:
    content: bytes
    transforms: tuple[str, ...]


@dataclass(frozen=True)
class _Grid:
    times: np.ndarray  # seconds since 1970-01-01 UTC
    lats: np.ndarray
    lons: np.ndarray
    u: np.ndarray
    v: np.ndarray


def _first(data: xr.Dataset, *names: str) -> str:
    for name in names:
        if name in data.variables:
            return name
    raise ForcingError("missing_variable", "missing: " + " or ".join(names))


def _read(content: bytes, u_name: str, v_name: str, notes: list[str]) -> tuple[_Grid, float | None]:
    if content[:8] != b"\x89HDF\r\n\x1a\n" and content[:3] != b"CDF":
        raise ForcingError("unsupported_format", "a NetCDF file is required")
    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as handle:
        handle.write(content)  # the NetCDF4 reader needs a file
    try:
        with xr.open_dataset(handle.name, engine="netcdf4") as data:
            time = _first(data, "valid_time", "time")
            lat, lon = _first(data, "latitude", "lat"), _first(data, "longitude", "lon")
            for name in (u_name, v_name):
                _first(data, name)
                if data[name].attrs.get("units") not in _SPEED_UNITS:
                    raise ForcingError("invalid_units", f"{name} must be in m/s")
            u, v, depth = data[u_name], data[v_name], None
            if "depth" in u.dims:
                level = int(np.argmin(data["depth"].values))
                depth = float(data["depth"].values[level])
                if not 0 <= depth <= MAX_SURFACE_DEPTH_M:
                    raise ForcingError("invalid_surface_layer", "no level within 1 m of the surface")
                u, v = u.isel(depth=level), v.isel(depth=level)
                notes.append(f"surface level at {depth:.3f} m selected")
            if u.dims != (time, lat, lon) or v.dims != (time, lat, lon):
                raise ForcingError("invalid_dimensions", f"expected ({time}, {lat}, {lon})")
            if u.size > MAX_VALUES:
                raise ForcingError("too_large", "too many grid values")
            if not np.issubdtype(data[time].dtype, np.datetime64):
                raise ForcingError("invalid_time", "time must be CF-encoded dates")
            seconds = (data[time].values - _EPOCH) / np.timedelta64(1, "s")
            lats = np.asarray(data[lat].values, dtype=float)
            lons = np.asarray(data[lon].values, dtype=float)
            u, v = np.array(u.values, dtype=float), np.array(v.values, dtype=float)
    except ForcingError:
        raise
    except Exception as error:  # a malformed file can fail anywhere inside the reader
        raise ForcingError("unreadable", f"not a readable NetCDF file ({type(error).__name__})")
    finally:
        os.unlink(handle.name)

    if len(seconds) < 2 or not np.all(np.diff(seconds) > 0):
        raise ForcingError("invalid_time", "need at least two strictly increasing timestamps")
    if lons.max() > 180:
        lons = np.where(lons > 180, lons - 360, lons)
        notes.append(f"{u_name}: longitude converted from 0..360")
    order_y, order_x = np.argsort(lats), np.argsort(lons)
    if not np.array_equal(order_y, np.arange(len(lats))):
        notes.append(f"{u_name}: latitude reordered to ascending")
    lats, lons = lats[order_y], lons[order_x]
    u, v = u[:, order_y][:, :, order_x], v[:, order_y][:, :, order_x]
    if np.isinf(u).any() or np.isinf(v).any():
        raise ForcingError("inconsistent_mask", "velocities contain infinity")
    return _Grid(seconds, lats, lons, u, v), depth


def forcing_from_era5_cmems(era5: bytes, cmems: bytes) -> Normalized:
    """One ATLAS NetCDF3 forcing file on the current grid and the wind time axis."""
    notes: list[str] = []
    wind, _ = _read(era5, "u10", "v10", notes)
    current, depth = _read(cmems, "uo", "vo", notes)
    if depth is None:
        raise ForcingError("invalid_surface_layer", "the current file must state its depth")
    cadence = float(np.diff(current.times).max())
    if cadence > MAX_CURRENT_CADENCE_S:
        raise ForcingError("cadence_too_coarse", "currents must be at most 6 h apart")
    if (current.lats[0] < wind.lats[0] or current.lats[-1] > wind.lats[-1]
            or current.lons[0] < wind.lons[0] or current.lons[-1] > wind.lons[-1]):
        raise ForcingError("spatial_coverage", "the wind file must cover the whole current grid")
    keep = (wind.times >= current.times[0]) & (wind.times <= current.times[-1])
    times = wind.times[keep]
    if len(times) < 2:
        raise ForcingError("time_coverage", "wind and currents do not overlap in time")

    # Land is where the current product never has a value. Elsewhere gaps stay invalid.
    water = np.isfinite(current.u).any(axis=0) & np.isfinite(current.v).any(axis=0)
    shape = (len(times), len(current.lats), len(current.lons))
    points = np.stack(np.meshgrid(times, current.lats, current.lons, indexing="ij"), axis=-1)

    def regrid(grid: _Grid, values: np.ndarray) -> np.ndarray:
        axes = (grid.times, grid.lats, grid.lons)
        return RegularGridInterpolator(axes, values)(points.reshape(-1, 3)).reshape(shape)

    def in_time(values: np.ndarray) -> np.ndarray:
        """Currents stay on their own grid: linear in time per node, exact on a sample time.

        A 3-D interpolator would give NaN at water nodes beside land even on exact grid points
        (a zero weight times a NaN neighbour), hiding valid coastal water as missing.
        """
        k = np.clip(np.searchsorted(current.times, times, side="right") - 1, 0,
                    len(current.times) - 2)
        w = ((times - current.times[k]) / (current.times[k + 1] - current.times[k]))[:, None, None]
        before, after = values[k], values[k + 1]
        blended = (1 - w) * before + w * after
        return np.where(w == 0, before, np.where(w == 1, after, blended))

    fields = {
        "u_current": in_time(current.u), "v_current": in_time(current.v),
        "u_wind": regrid(wind, wind.u[...]), "v_wind": regrid(wind, wind.v),
    }
    valid = np.logical_and.reduce([np.isfinite(a) for a in fields.values()]) & water[None]
    notes += [
        "currents interpolated linearly in time to the wind times on their own grid, exact at "
        "sample times; no extrapolation",
        "wind interpolated bilinearly to the current grid; no extrapolation",
        "land taken as nodes where the current product never has a value",
    ]
    out = xr.Dataset(
        {name: (("time", "lat", "lon"), np.where(valid, a, np.nan).astype("float32"),
                {"units": "m/s"}) for name, a in fields.items()}
        | {
            "water_mask": (("lat", "lon"), water.astype("int8")),
            "valid_mask": (("time", "lat", "lon"), valid.astype("int8")),
        },
        coords={
            "time": ("time", times, {"units": "seconds since 1970-01-01 00:00:00",
                                     "calendar": "standard"}),
            "lat": current.lats, "lon": current.lons,
        },
        attrs={"surface_depth_m": depth, "time_zone": "UTC", "crs": "EPSG:4326",
               "includes_stokes_drift": "false"},
    )
    return Normalized(bytes(out.to_netcdf(engine="scipy")), tuple(notes))


def ais_from_marine_cadastre(content: bytes, source_id: str) -> Normalized:
    """ATLAS AIS CSV. Rows are only renamed; reconciliation still happens at intake."""
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    columns = {"MMSI", "BaseDateTime", "LAT", "LON"}
    missing = sorted(columns - set(reader.fieldnames or ()))
    if missing:
        raise ValueError("missing columns: " + ", ".join(missing))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["vessel_id", "timestamp", "lon", "lat", "sog_knots", "cog_degrees",
                     "source_id"])
    for row in reader:
        time = row["BaseDateTime"].strip()
        writer.writerow([
            row["MMSI"].strip(), time if time.endswith("Z") or not time else time + "Z",
            row["LON"].strip(), row["LAT"].strip(), (row.get("SOG") or "").strip(),
            (row.get("COG") or "").strip(), source_id,
        ])
    return Normalized(out.getvalue().encode(), (
        "columns renamed from MarineCadastre; BaseDateTime read as UTC (provider convention)",
    ))
