"""Turn final particle positions into a perturbed synthetic slick polygon (not a detection)."""

from dataclasses import dataclass

import numpy as np
import shapely
from scipy import ndimage
from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from atlas_evaluation.geo import local_projection

CELL_M = 100.0
SMOOTH_M = 200.0


@dataclass(frozen=True)
class Perturbation:
    mass_fraction: float
    edge_m: float  # positive dilates, negative erodes
    shift_east_m: float
    shift_north_m: float


def random_perturbation(rng: np.random.Generator) -> Perturbation:
    return Perturbation(
        mass_fraction=rng.uniform(0.92, 0.97),
        edge_m=rng.uniform(-50.0, 100.0),
        shift_east_m=rng.normal(0, 140.0),
        shift_north_m=rng.normal(0, 140.0),
    )


NO_PERTURBATION = Perturbation(0.95, 0.0, 0.0, 0.0)


def footprint(lon, lat, perturbation: Perturbation) -> Polygon | MultiPolygon:
    lon0, lat0 = float(np.mean(lon)), float(np.mean(lat))
    to_m, to_deg = local_projection(lon0, lat0)
    x, y = to_m(lon, lat)
    pad = 4 * SMOOTH_M
    x_edges = np.arange(x.min() - pad, x.max() + pad + CELL_M, CELL_M)
    y_edges = np.arange(y.min() - pad, y.max() + pad + CELL_M, CELL_M)
    density = np.histogram2d(y, x, bins=(y_edges, x_edges))[0]
    density = ndimage.gaussian_filter(density, SMOOTH_M / CELL_M, mode="constant")

    ordered = np.sort(density.ravel())[::-1]
    index = np.searchsorted(np.cumsum(ordered), perturbation.mass_fraction * ordered.sum())
    mask = density >= ordered[index]

    boxes = []
    for row in range(mask.shape[0]):  # one box per horizontal run of cells
        edges = np.flatnonzero(np.diff(np.concatenate(([0], mask[row].astype(np.int8), [0]))))
        for first, last in zip(edges[::2], edges[1::2], strict=True):
            boxes.append(
                shapely.box(x_edges[first], y_edges[row], x_edges[last], y_edges[row + 1])
            )
    shape = unary_union(boxes).simplify(1.2 * CELL_M)
    changed = shape.buffer(perturbation.edge_m, quad_segs=2)
    shape = shape if changed.is_empty else changed
    shape = shapely.affinity.translate(
        shape, perturbation.shift_east_m, perturbation.shift_north_m
    )
    return _clean(shapely.transform(shape, to_deg, interleaved=False))


def _clean(geometry) -> Polygon | MultiPolygon:
    """Valid, rounded polygons; fragments under 5% of the largest part are dropped."""
    geometry = shapely.make_valid(shapely.set_precision(shapely.make_valid(geometry), 1e-6))
    parts = [
        part
        for part in shapely.get_parts(shapely.get_parts(geometry))
        if isinstance(part, Polygon) and not part.is_empty
    ]
    largest = max(part.area for part in parts)
    parts = [orient(part) for part in parts if part.area >= 0.05 * largest]
    parts.sort(key=lambda part: part.bounds)
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def to_geojson(geometry) -> dict:
    def rounded(value):
        if isinstance(value, (list, tuple)):
            return [rounded(item) for item in value]
        return round(float(value), 6)

    shape = mapping(geometry)
    return {"type": shape["type"], "coordinates": rounded(shape["coordinates"])}
