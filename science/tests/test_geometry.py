"""Validation and metrics against references that do not reuse the implementation's method."""

import math

import pytest
from pyproj import Geod

from atlas_science.geometry import GeometryError, characterize, parse_geometry

GEOD = Geod(ellps="WGS84")
A, E = 6378137.0, 0.0818191908426215


def polygon(*rings):
    return {"type": "Polygon", "coordinates": [list(map(list, ring)) for ring in rings]}


def box(west, south, east, north):
    return [(west, south), (east, south), (east, north), (west, north), (west, south)]


def measure(data):
    return characterize(parse_geometry(data))


def rectangle(length, width, bearing, lon=72.0, lat=15.0):
    """Corners placed with forward geodesics: the major axis points along `bearing`."""
    corners = []
    for along, across in ((1, 1), (1, -1), (-1, -1), (-1, 1)):
        x, y, _ = GEOD.fwd(lon, lat, bearing if along > 0 else bearing + 180, length / 2)
        x, y, _ = GEOD.fwd(x, y, bearing + 90 * across, width / 2)
        corners.append((x, y))
    return corners + corners[:1]


def circle(radius, lon=72.0, lat=15.0, sides=360):
    points = [GEOD.fwd(lon, lat, i * 360 / sides, radius)[:2] for i in range(sides)]
    return points + points[:1]


def ellipsoidal_cell_area(west, south, east, north):
    """Closed-form area between two meridians and two parallels on WGS84."""

    def zone(lat):
        s = math.sin(math.radians(lat))
        return s / (1 - E * E * s * s) + math.log((1 + E * s) / (1 - E * s)) / (2 * E)

    b2 = A * A * (1 - E * E)
    return b2 / 2 * math.radians(east - west) * (zone(north) - zone(south))


@pytest.mark.parametrize("latitude", [0.0, 15.0, 60.0])
def test_area_matches_closed_form_ellipsoidal_cell(latitude):
    cell = (72.0, latitude, 72.1, latitude + 0.1)
    assert measure(polygon(box(*cell))).area_m2 == pytest.approx(
        ellipsoidal_cell_area(*cell), rel=1e-4)


def test_perimeter_of_an_equatorial_cell():
    # Two equatorial-length edges (a * dlon) and two meridian edges of 0.1 degree at the equator.
    expected = 2 * A * math.radians(0.1) + 2 * 11057.43
    assert measure(polygon(box(0, 0, 0.1, 0.1))).perimeter_m == pytest.approx(expected, rel=1e-5)


def test_rectangle_area_perimeter_compactness_and_ratio():
    m = measure(polygon(rectangle(4000, 1000, 40)))
    assert m.area_m2 == pytest.approx(4e6, rel=1e-4)
    assert m.area_km2 == pytest.approx(4.0, rel=1e-4)
    assert m.perimeter_m == pytest.approx(10_000, rel=1e-4)
    assert m.compactness == pytest.approx(4 * math.pi * 4e6 / 1e8, rel=1e-4)
    assert m.axis_ratio == pytest.approx(4.0, rel=1e-3)
    assert (m.centroid_lon, m.centroid_lat) == (pytest.approx(72, abs=1e-5), pytest.approx(15, abs=1e-5))
    assert m.min_lon < 72 < m.max_lon and m.min_lat < 15 < m.max_lat


@pytest.mark.parametrize("bearing", [0, 30, 90, 135, 179])
def test_orientation_is_clockwise_from_north_modulo_180(bearing):
    orientation = measure(polygon(rectangle(5000, 500, bearing))).orientation_deg
    assert 0 <= orientation < 180
    assert min(abs(orientation - bearing), 180 - abs(orientation - bearing)) < 0.1
    opposite = measure(polygon(rectangle(5000, 500, bearing + 180))).orientation_deg
    assert min(abs(opposite - orientation), 180 - abs(opposite - orientation)) < 0.1


def test_orientation_undefined_below_the_v3_axis_ratio():
    assert measure(polygon(rectangle(1190, 1000, 25))).orientation_deg is None
    assert measure(polygon(rectangle(1210, 1000, 25))).orientation_deg is not None
    assert measure(polygon(rectangle(1000, 1000, 25))).orientation_deg is None


def test_circle():
    m = measure(polygon(circle(1000)))
    assert m.area_m2 == pytest.approx(0.5 * 360 * 1000**2 * math.sin(math.radians(1)), rel=1e-4)
    assert m.compactness == pytest.approx(1.0, abs=1e-3)
    assert m.orientation_deg is None and m.axis_ratio == pytest.approx(1.0, abs=1e-3)


def test_holes_subtract_area_and_add_perimeter():
    outer, inner = rectangle(4000, 4000, 0), rectangle(2000, 2000, 0)
    m = measure(polygon(outer, inner))
    assert m.area_m2 == pytest.approx(12e6, rel=1e-4)
    assert m.perimeter_m == pytest.approx(24_000, rel=1e-4)
    assert (m.part_count, m.hole_count) == (1, 1)


def test_off_centre_hole_moves_the_centroid_away_from_it():
    hole = rectangle(1000, 1000, 0, *GEOD.fwd(72, 15, 90, 1000)[:2])
    assert measure(polygon(rectangle(4000, 4000, 0), hole)).centroid_lon < 72


def test_multipolygon_sums_parts_and_orients_the_combined_area():
    east = GEOD.fwd(72, 15, 90, 6000)[:2]
    data = {"type": "MultiPolygon", "coordinates": [
        [rectangle(1000, 1000, 0)], [rectangle(1000, 1000, 0, *east)]]}
    m = measure(data)
    assert m.area_m2 == pytest.approx(2e6, rel=1e-4)
    assert m.perimeter_m == pytest.approx(8000, rel=1e-4)
    assert m.part_count == 2 and m.orientation_deg == pytest.approx(90, abs=0.1)


def test_metrics_do_not_depend_on_winding_start_vertex_or_vertex_density():
    ring = rectangle(3000, 800, 63)
    open_ring = ring[:-1]
    rotated = open_ring[2:] + open_ring[:2]
    dense = []
    for (x0, y0), (x1, y1) in zip(ring[:-1], ring[1:], strict=True):
        dense += [(x0 + (x1 - x0) * i / 50, y0 + (y1 - y0) * i / 50) for i in range(50)]
    reference = measure(polygon(ring))
    assert measure(polygon(ring)) == reference  # exactly reproducible
    for variant in (ring[::-1], rotated + rotated[:1], dense + dense[:1]):
        m = measure(polygon(variant))
        for name in ("area_m2", "perimeter_m", "axis_ratio", "orientation_deg", "centroid_lon"):
            assert getattr(m, name) == pytest.approx(getattr(reference, name), rel=1e-5), name


def test_validated_geometry_keeps_the_submitted_coordinates():
    ring = rectangle(3000, 800, 10)[::-1]
    assert list(parse_geometry(polygon(ring)).exterior.coords) == ring


SQUARE = box(0, 0, 1, 1)


@pytest.mark.parametrize(
    ("reason", "data"),
    [
        ("invalid_topology", polygon([(0, 0), (1, 1), (1, 0), (0, 1.5), (0, 0)])),
        ("invalid_topology", polygon(SQUARE, box(2, 2, 3, 3))),  # hole outside
        ("invalid_topology", {"type": "MultiPolygon",
                              "coordinates": [[SQUARE], [box(0.5, 0.5, 1.5, 1.5)]]}),
        ("empty", {"type": "Polygon", "coordinates": []}),
        ("empty", {"type": "MultiPolygon", "coordinates": []}),
        ("zero_area", polygon([(0, 0), (1, 1), (2, 2), (0, 0)])),
        ("zero_area", polygon([(1, 1), (1, 1), (1, 1), (1, 1)])),
        ("zero_area", polygon(box(0, 0, 1e-9, 1e-9))),
        ("invalid_ring", polygon(SQUARE[:-1])),
        ("invalid_ring", polygon([(0, 0), (1, 0), (0, 0)])),
        ("non_finite", polygon([(0, 0), (1, float("nan")), (1, 1), (0, 0)])),
        ("non_finite", polygon([(0, 0), (float("inf"), 0), (1, 1), (0, 0)])),
        ("non_finite", polygon([(0, 0), (10**400, 0), (1, 1), (0, 0)])),
        ("out_of_range", polygon(box(180.5, 0, 181, 1))),
        ("out_of_range", polygon(box(0, 90.5, 1, 91))),
        ("polar", polygon(box(0, 80.5, 1, 81))),
        ("polar", polygon(box(0, -81, 1, -80.5))),
        ("antimeridian", polygon([(179.5, 0), (-179.5, 0), (-179.5, 1), (179.5, 0)])),
        ("antimeridian", polygon(box(179, 0, 180, 1))),
        ("too_large", polygon(box(0, 0, 11, 1))),
        ("unsupported_type", {"type": "Point", "coordinates": [0, 0]}),
        ("unsupported_type", {"type": "GeometryCollection", "geometries": []}),
        ("unsupported_crs", {**polygon(SQUARE), "crs": {"type": "name"}}),
        ("malformed", polygon([(0, 0, 5), (1, 0, 5), (1, 1, 5), (0, 0, 5)])),
        ("malformed", polygon([("0", 0), (1, 0), (1, 1), ("0", 0)])),
        ("malformed", polygon([(True, 0), (1, 0), (1, 1), (True, 0)])),
        ("malformed", {"type": "Polygon", "coordinates": "x"}),
        ("malformed", None),
    ],
)
def test_rejected_without_repair(reason, data):
    with pytest.raises(GeometryError) as error:
        parse_geometry(data)
    assert error.value.reason == reason


def test_vertex_limit():
    with pytest.raises(GeometryError, match="too_many_vertices"):
        parse_geometry(polygon([(0, 0)] * 50_001))
