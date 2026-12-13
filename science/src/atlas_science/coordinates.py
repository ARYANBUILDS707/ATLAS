"""Coordinate handling (Q9): geodesic position updates on WGS84.

Velocities stay east/north. A step's displacement is applied along a geodesic, so no projected frame
has to be rotated or rescaled. The local azimuthal equidistant frame is for buffering geometry and
building metric grids, not for applying velocities.
"""

import numpy as np
from pyproj import CRS, Geod, Transformer

_GEOD = Geod(ellps="WGS84")


def displace(lon, lat, east_m, north_m):
    """Move positions by east/north displacements in metres, all particles at once."""
    lon, lat, east, north = np.broadcast_arrays(
        *(np.asarray(v, float) for v in (lon, lat, east_m, north_m))
    )
    distance = np.hypot(east, north)
    moved_lon, moved_lat, _ = _GEOD.fwd(
        lon.ravel(), lat.ravel(), np.degrees(np.arctan2(east, north)).ravel(), distance.ravel()
    )
    still = distance == 0
    return (
        np.where(still, lon, np.reshape(moved_lon, lon.shape)),
        np.where(still, lat, np.reshape(moved_lat, lat.shape)),
    )


class LocalFrame:
    """Metres east and north of a centre; distances from the centre are exact."""

    def __init__(self, lon0: float, lat0: float) -> None:
        crs = CRS.from_proj4(f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +ellps=WGS84 +units=m")
        self._transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)

    def to_metres(self, lon, lat):
        return self._transformer.transform(lon, lat)

    def to_degrees(self, x, y):
        return self._transformer.transform(x, y, direction="INVERSE")
