"""Initial particles spread uniformly by area inside the observed slick (V3 p8).

The polygon is triangulated in an equal-area projection. Each member samples along the cumulative
triangle area at evenly spaced positions with a random offset, so every component receives its area
share to within one particle per member, and holes receive none.
"""

import numpy as np
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import MultiPolygon, Polygon

from atlas_science.interfaces import Particles
from atlas_science.uncertainty import seeding_generator

_DENSIFY_DEG = 0.001  # keeps projected edges on the lon/lat edges to well under a millimetre
_REDRAWS = 100


def _triangles(geometry) -> tuple[np.ndarray, Transformer]:
    """(triangle, 3, xy) in a Lambert azimuthal equal-area frame centred on the slick."""
    centre = geometry.centroid
    crs = CRS.from_proj4(f"+proj=laea +lat_0={centre.y} +lon_0={centre.x} +ellps=WGS84 +units=m")
    transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    projected = shapely.transform(
        shapely.segmentize(geometry, _DENSIFY_DEG), transformer.transform, interleaved=False
    )
    parts = shapely.get_parts(projected)
    triangles = shapely.get_parts(shapely.constrained_delaunay_triangles(parts))
    corners = shapely.get_coordinates(triangles).reshape(len(triangles), 4, 2)[:, :3]
    return corners, transformer


def seed_particles(
    slick: Polygon | MultiPolygon, members: int, per_member: int, seed: int
) -> Particles:
    """`members * per_member` particles of equal weight, ordered by member."""
    corners, transformer = _triangles(slick)
    a, b, c = corners[:, 0], corners[:, 1], corners[:, 2]
    areas = 0.5 * np.abs(
        (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    )
    cumulative = np.cumsum(areas)
    shapely.prepare(slick)

    lons, lats = [], []
    for member in range(members):
        rng = seeding_generator(seed, member)
        targets = (np.arange(per_member) + rng.random()) / per_member * cumulative[-1]
        chosen = np.minimum(np.searchsorted(cumulative, targets, "right"), len(areas) - 1)
        lon = np.empty(per_member)
        lat = np.empty(per_member)
        pending = np.arange(per_member)
        for _ in range(_REDRAWS):
            index = chosen[pending]
            r1, r2 = np.sqrt(rng.random(pending.size)), rng.random(pending.size)
            points = (
                (1 - r1)[:, None] * a[index]
                + (r1 * (1 - r2))[:, None] * b[index]
                + (r1 * r2)[:, None] * c[index]
            )
            lon[pending], lat[pending] = transformer.transform(
                points[:, 0], points[:, 1], direction="INVERSE"
            )
            # Rounding can put a point just across an edge; redraw it in the same triangle.
            pending = pending[~shapely.intersects_xy(slick, lon[pending], lat[pending])]
            if not pending.size:
                break
        else:
            raise ValueError("could not place every particle inside the slick")
        lons.append(lon)
        lats.append(lat)

    total = members * per_member
    return Particles(
        np.concatenate(lons),
        np.concatenate(lats),
        np.repeat(np.arange(members), per_member),
        np.full(total, 1.0 / total),
    )
