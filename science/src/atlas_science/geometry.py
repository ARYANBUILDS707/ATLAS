"""Slick geometry validation and characterization (V3 p6). Invalid input is rejected, never repaired.

Input: GeoJSON Polygon or MultiPolygon in WGS84 longitude/latitude.

Area and perimeter are WGS84 geodesic, ring by ring: holes subtract area and add perimeter, and
MultiPolygon parts are summed. Centroid and axes use polygon second moments (independent of vertex
density) in a Lambert azimuthal equal-area projection centred on the slick. Orientation is the
major axis in degrees clockwise from true north, in [0, 180), and is None when the axis ratio is
below 1.2. Geometry says nothing about thickness, volume, age or composition.
"""

import math
from collections.abc import Mapping

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict
from pyproj import CRS, Geod, Transformer
from shapely.geometry import MultiPolygon, Polygon
from shapely.validation import explain_validity

METRICS_VERSION = "1.0"
ORIENTATION_MIN_AXIS_RATIO = 1.2  # V3 p6, provisional
# Provisional engineering limits, not V3 values.
MAX_VERTICES = 50_000
MAX_ABS_LATITUDE = 80.0
MAX_EXTENT_DEGREES = 10.0
MIN_AREA_M2 = 1.0

_GEOD = Geod(ellps="WGS84")


class GeometryError(ValueError):
    """`reason` is a stable code. Messages never repeat input coordinates."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason = reason
        self.message = message


class SlickMetrics(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    metrics_version: str
    area_m2: float
    area_km2: float
    perimeter_m: float
    compactness: float
    centroid_lon: float
    centroid_lat: float
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float
    axis_ratio: float
    orientation_deg: float | None
    part_count: int
    hole_count: int
    vertex_count: int


def _list(value: object, what: str) -> list:
    if not isinstance(value, list | tuple):
        raise GeometryError("malformed", f"{what} must be an array")
    if not value:
        raise GeometryError("empty", f"{what} is empty")
    return list(value)


def _position(value: object) -> tuple[float, float]:
    if not isinstance(value, list | tuple) or len(value) != 2:
        raise GeometryError("malformed", "each position must be [longitude, latitude]")
    if any(isinstance(v, bool) or not isinstance(v, int | float) for v in value):
        raise GeometryError("malformed", "coordinates must be numbers")
    try:
        lon, lat = float(value[0]), float(value[1])
    except OverflowError:
        raise GeometryError("non_finite", "coordinates must be finite") from None
    if not (math.isfinite(lon) and math.isfinite(lat)):
        raise GeometryError("non_finite", "coordinates must be finite")
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise GeometryError("out_of_range", "longitude or latitude is outside WGS84 limits")
    return lon, lat


def parse_geometry(data: object) -> Polygon | MultiPolygon:
    """Validate GeoJSON and return it unchanged as a Shapely geometry."""
    if not isinstance(data, Mapping):
        raise GeometryError("malformed", "geometry must be an object")
    if data.get("type") not in ("Polygon", "MultiPolygon"):
        raise GeometryError("unsupported_type", "only Polygon and MultiPolygon are accepted")
    if "crs" in data:
        raise GeometryError("unsupported_crs", "coordinates must be WGS84 without a crs member")

    raw = _list(data.get("coordinates"), "coordinates")
    polygons = [raw] if data["type"] == "Polygon" else raw
    parts, count = [], 0
    for polygon in polygons:
        rings = []
        for ring in _list(polygon, "polygon"):
            ring = _list(ring, "ring")
            count += len(ring)
            if count > MAX_VERTICES:
                raise GeometryError("too_many_vertices", f"more than {MAX_VERTICES} vertices")
            points = [_position(p) for p in ring]
            if len(points) < 4:
                raise GeometryError("invalid_ring", "a ring needs at least four positions")
            if points[0] != points[-1]:  # checked here because Shapely would close it silently
                raise GeometryError("invalid_ring", "a ring is not closed")
            rings.append(points)
        parts.append(rings)

    lons = [lon for part in parts for ring in part for lon, _ in ring]
    lats = [lat for part in parts for ring in part for _, lat in ring]
    if max(abs(lat) for lat in lats) > MAX_ABS_LATITUDE:
        raise GeometryError("polar", f"latitudes beyond {MAX_ABS_LATITUDE} degrees are unsupported")
    if max(abs(lon) for lon in lons) == 180 or max(lons) - min(lons) > 180:
        raise GeometryError("antimeridian", "antimeridian geometry is unsupported")
    if max(max(lons) - min(lons), max(lats) - min(lats)) > MAX_EXTENT_DEGREES:
        raise GeometryError("too_large", f"extent exceeds {MAX_EXTENT_DEGREES} degrees")

    shapes = [Polygon(rings[0], rings[1:]) for rings in parts]
    geometry = shapes[0] if data["type"] == "Polygon" else MultiPolygon(shapes)
    if any(shapely.convex_hull(shapely.Polygon(rings[0])).area == 0 for rings in parts):
        raise GeometryError("zero_area", "a ring encloses no area")
    if not geometry.is_valid:
        reason = explain_validity(geometry).split("[")[0].strip()
        raise GeometryError("invalid_topology", reason)
    if _geodesic(geometry)[0] < MIN_AREA_M2:
        raise GeometryError("zero_area", f"area is below {MIN_AREA_M2} square metre")
    return geometry


def _parts(geometry: Polygon | MultiPolygon) -> list[Polygon]:
    return list(geometry.geoms) if isinstance(geometry, MultiPolygon) else [geometry]


def _rings(geometry):
    """(coordinates, sign): +1 for exterior rings, -1 for holes."""
    for part in _parts(geometry):
        yield np.asarray(part.exterior.coords), 1.0
        for hole in part.interiors:
            yield np.asarray(hole.coords), -1.0


def _geodesic(geometry) -> tuple[float, float]:
    area = perimeter = 0.0
    for ring, sign in _rings(geometry):
        ring_area, ring_perimeter = _GEOD.polygon_area_perimeter(ring[:, 0], ring[:, 1])
        area += sign * abs(ring_area)
        perimeter += ring_perimeter
    return area, perimeter


def _projection(lon: float, lat: float) -> Transformer:
    crs = CRS.from_proj4(f"+proj=laea +lat_0={lat} +lon_0={lon} +ellps=WGS84 +units=m")
    return Transformer.from_crs("EPSG:4326", crs, always_xy=True)


def _moments(geometry, transformer: Transformer):
    """Area, first and second moments of the projected region (Green's theorem)."""
    totals = np.zeros(6)
    for ring, sign in _rings(geometry):
        x, y = (np.asarray(v) for v in transformer.transform(ring[:, 0], ring[:, 1]))
        x0, x1, y0, y1 = x[:-1], x[1:], y[:-1], y[1:]
        cross = x0 * y1 - x1 * y0
        area = cross.sum() / 2
        values = np.array([
            area,
            ((x0 + x1) * cross).sum() / 6,
            ((y0 + y1) * cross).sum() / 6,
            ((x0 * x0 + x0 * x1 + x1 * x1) * cross).sum() / 12,
            ((y0 * y0 + y0 * y1 + y1 * y1) * cross).sum() / 12,
            ((x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * cross).sum() / 24,
        ])
        totals += sign * math.copysign(1.0, area) * values  # independent of winding direction
    return totals


def characterize(geometry: Polygon | MultiPolygon) -> SlickMetrics:
    """Metrics of a geometry returned by `parse_geometry`."""
    area, perimeter = _geodesic(geometry)
    min_lon, min_lat, max_lon, max_lat = geometry.bounds

    # Project about the box centre to find the centroid, then about the centroid so that the
    # projected y axis points to true north there.
    first = _projection((min_lon + max_lon) / 2, (min_lat + max_lat) / 2)
    a, mx, my, *_ = _moments(geometry, first)
    centroid_lon, centroid_lat = first.transform(mx / a, my / a, direction="INVERSE")
    a, mx, my, xx, yy, xy = _moments(geometry, _projection(centroid_lon, centroid_lat))

    cx, cy = mx / a, my / a
    cov_xx, cov_yy, cov_xy = xx / a - cx * cx, yy / a - cy * cy, xy / a - cx * cy
    spread = math.hypot(cov_xx - cov_yy, 2 * cov_xy)
    major, minor = (cov_xx + cov_yy + spread) / 2, (cov_xx + cov_yy - spread) / 2
    ratio = math.sqrt(major / minor)
    orientation = None
    if ratio >= ORIENTATION_MIN_AXIS_RATIO:
        from_east = math.degrees(0.5 * math.atan2(2 * cov_xy, cov_xx - cov_yy))
        orientation = (90.0 - from_east) % 180.0

    parts = _parts(geometry)
    return SlickMetrics(
        metrics_version=METRICS_VERSION,
        area_m2=area,
        area_km2=area / 1e6,
        perimeter_m=perimeter,
        compactness=4 * math.pi * area / perimeter**2,
        centroid_lon=centroid_lon,
        centroid_lat=centroid_lat,
        min_lon=min_lon,
        min_lat=min_lat,
        max_lon=max_lon,
        max_lat=max_lat,
        axis_ratio=ratio,
        orientation_deg=orientation,
        part_count=len(parts),
        hole_count=sum(len(part.interiors) for part in parts),
        vertex_count=int(shapely.get_num_coordinates(geometry)),
    )
