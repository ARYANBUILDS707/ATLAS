"""forcing.nc: what inference is given. NetCDF3 through SciPy, so identical input gives identical bytes."""

from datetime import datetime, timedelta

import numpy as np
import xarray as xr

from atlas_evaluation.fields import Fields

SPACING_DEG = 0.1
CADENCE_S = 3600
VELOCITY_VARIABLES = ("u_current", "v_current", "u_wind", "v_wind")


def axis(centre: float, half_width: float) -> np.ndarray:
    steps = round(half_width / SPACING_DEG)
    return np.round(centre + np.arange(-steps, steps + 1) * SPACING_DEG, 4)


def hourly(start: datetime, end: datetime) -> list[datetime]:
    """Whole hours covering [start, end]."""
    first = start.replace(minute=0, second=0, microsecond=0)
    count = int((end - first).total_seconds() // CADENCE_S)
    if first + timedelta(seconds=count * CADENCE_S) < end:
        count += 1
    return [first + timedelta(seconds=i * CADENCE_S) for i in range(count + 1)]


def dataset(
    fields: Fields,
    times: list[datetime],
    observation: datetime,
    lats: np.ndarray,
    lons: np.ndarray,
    missing_box: tuple[float, float, float] | None = None,
) -> xr.Dataset:
    """Sample the fields. `missing_box` (lon, lat, half width) leaves those cells without data."""
    lon_grid, lat_grid = np.meshgrid(lons, lats)
    values = {name: np.empty((len(times), lats.size, lons.size), "f4") for name in VELOCITY_VARIABLES}
    for i, time in enumerate(times):
        t = (time - observation).total_seconds()
        cu, cv = fields.current(lon_grid, lat_grid, t)
        wu, wv = fields.wind(lon_grid, lat_grid, t)
        for name, field in zip(VELOCITY_VARIABLES, (cu, cv, wu, wv), strict=True):
            values[name][i] = field

    valid = np.ones((len(times), lats.size, lons.size), "i1")
    if missing_box is not None:
        lon, lat, half = missing_box
        hole = (np.abs(lon_grid - lon) <= half) & (np.abs(lat_grid - lat) <= half)
        valid[:, hole] = 0
        for name in VELOCITY_VARIABLES:
            values[name][:, hole] = np.nan

    dims = ("time", "lat", "lon")
    data = {name: (dims, array, {"units": "m/s"}) for name, array in values.items()}
    data["water_mask"] = (("lat", "lon"), np.ones((lats.size, lons.size), "i1"),
                          {"flag_meanings": "land water"})
    data["valid_mask"] = (dims, valid, {"flag_meanings": "no_data valid"})
    stamps = np.array([time.replace(tzinfo=None) for time in times], dtype="datetime64[ns]")
    return xr.Dataset(
        data,
        coords={
            "time": stamps,
            "lat": ("lat", lats, {"units": "degrees_north"}),
            "lon": ("lon", lons, {"units": "degrees_east"}),
        },
        attrs={
            "data_mode": "synthetic",
            "time_zone": "UTC",
            "surface_depth_m": 0.0,
            "includes_stokes_drift": "false",
            "includes_tides": "true",
            "crs": "EPSG:4326",
        },
    )


def to_bytes(data: xr.Dataset) -> bytes:
    encoding = {"time": {"units": "seconds since 1970-01-01 00:00:00", "dtype": "float64",
                         "calendar": "proleptic_gregorian"}}
    return bytes(data.to_netcdf(engine="scipy", format="NETCDF3_64BIT", encoding=encoding))
