"""WGS84 helpers. Angles in degrees, distances in metres."""

import numpy as np
from pyproj import CRS, Geod, Transformer

GEOD = Geod(ellps="WGS84")
_A = 6378137.0
_E2 = 6.69437999014e-3
KNOT_MS = 1852.0 / 3600.0


def radii(lat_deg):
    """Meridional (M) and prime-vertical (N) radii of curvature at a latitude."""
    s2 = np.sin(np.radians(lat_deg)) ** 2
    n = _A / np.sqrt(1.0 - _E2 * s2)
    m = n * (1.0 - _E2) / (1.0 - _E2 * s2)
    return m, n


def degrees_per_second(lat_deg, u_ms, v_ms):
    """(dlon/dt, dlat/dt) in degrees per second for east (u) and north (v) velocities."""
    m, n = radii(lat_deg)
    return (
        np.degrees(u_ms / (n * np.cos(np.radians(lat_deg)))),
        np.degrees(v_ms / m),
    )


def offset(lon, lat, east_m, north_m):
    """Shift positions by local east/north displacements (short distances only)."""
    m, n = radii(lat)
    return (
        lon + np.degrees(east_m / (n * np.cos(np.radians(lat)))),
        lat + np.degrees(north_m / m),
    )


def local_projection(lon0: float, lat0: float):
    """Azimuthal equidistant transforms (to metres, to degrees) centred on a point."""
    crs = CRS.from_proj4(f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +ellps=WGS84 +units=m")
    forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    backward = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    return forward.transform, backward.transform


def distance_m(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = np.broadcast_arrays(lon1, lat1, lon2, lat2)
    return GEOD.inv(lon1, lat1, lon2, lat2)[2]
