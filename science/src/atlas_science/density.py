"""Time-indexed origin plausibility H(t, x, y) and its highest-density mass regions (V3 p9).

One equal-area grid serves every time slice. H is the weighted particle histogram of a slice,
normalized to sum to one; the fraction of original weight it represents is kept beside it, so
normalizing never hides loss. Values are conditional on the transport model. They are not
probabilities of where the source was, and the mass regions are not confidence regions.
"""

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
import shapely
from pyproj import CRS, Transformer
from scipy import ndimage
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from atlas_science.config import ScientificConfig
from atlas_science.preflight import Box
from atlas_science.transport import TransportResult

MAX_GRID_VALUES = 30_000_000
_EPS = 1e-12


class Quality(IntEnum):
    NORMAL = 0
    DEGRADED = 1  # cannot support a strong lead (C01)
    INVALID = 2  # excluded from scoring


@dataclass(frozen=True)
class Grid:
    """Square cells [edge, next edge) in a Lambert azimuthal equal-area frame (metres)."""

    crs_proj4: str
    cell_m: float
    x0: float
    y0: float
    nx: int
    ny: int

    @property
    def x_centres(self) -> np.ndarray:
        return self.x0 + (np.arange(self.nx) + 0.5) * self.cell_m

    @property
    def y_centres(self) -> np.ndarray:
        return self.y0 + (np.arange(self.ny) + 0.5) * self.cell_m

    def transformer(self) -> Transformer:
        return Transformer.from_crs("EPSG:4326", CRS.from_proj4(self.crs_proj4), always_xy=True)

    def cells(self, x, y):
        """(column, row, inside) of projected positions."""
        column = np.floor((x - self.x0) / self.cell_m)
        row = np.floor((y - self.y0) / self.cell_m)
        inside = (column >= 0) & (column < self.nx) & (row >= 0) & (row < self.ny)
        return (
            np.where(inside, column, 0).astype(np.intp),
            np.where(inside, row, 0).astype(np.intp),
            inside,
        )


def build_grid(centre_lon: float, centre_lat: float, domain: Box, cell_m: float) -> Grid:
    """A grid covering the preflighted domain, with edges on multiples of the cell size."""
    crs = (f"+proj=laea +lat_0={centre_lat} +lon_0={centre_lon} +ellps=WGS84 +units=m "
           "+type=crs")
    outline = shapely.segmentize(
        shapely.box(domain.min_lon, domain.min_lat, domain.max_lon, domain.max_lat), 0.02
    )
    transformer = Transformer.from_crs("EPSG:4326", CRS.from_proj4(crs), always_xy=True)
    x, y = transformer.transform(*shapely.get_coordinates(outline).T)
    x0, y0 = np.floor(np.min(x) / cell_m) * cell_m, np.floor(np.min(y) / cell_m) * cell_m
    nx = int(np.ceil((np.max(x) - x0) / cell_m))
    ny = int(np.ceil((np.max(y) - y0) / cell_m))
    return Grid(crs, float(cell_m), float(x0), float(y0), nx, ny)


@dataclass(frozen=True)
class OriginDensity:
    """Slices are in the transport run's time order. Invalid slices of `density` are NaN."""

    grid: Grid
    density: np.ndarray  # (time, ny, nx), each valid slice sums to 1
    surviving_fraction: np.ndarray  # alive after transport
    grid_fraction: np.ndarray  # alive and on the grid: what `density` represents
    overflow_fraction: np.ndarray  # alive but off the grid
    quality: np.ndarray  # Quality values

    def usable(self, index: int) -> np.ndarray | None:
        """The slice for scoring, or None when it must not contribute."""
        return None if self.quality[index] == Quality.INVALID else self.density[index]


def compute_density(result: TransportResult, grid: Grid, config: ScientificConfig) -> OriginDensity:
    times, count = result.alive.shape
    if times * grid.nx * grid.ny > MAX_GRID_VALUES:
        raise ValueError("density grid is too large; increase the cell size")
    time_index, particle = np.nonzero(result.alive)
    x, y = grid.transformer().transform(
        result.lon[time_index, particle], result.lat[time_index, particle]
    )
    column, row, inside = grid.cells(x, y)
    total = result.weight.sum()
    flat = (time_index * grid.ny + row) * grid.nx + column
    mass = np.bincount(
        flat[inside], result.weight[particle[inside]] / total, times * grid.ny * grid.nx
    ).reshape(times, grid.ny, grid.nx)

    surviving = result.survival
    on_grid = mass.sum(axis=(1, 2))
    gates = config.gates
    quality = np.full(times, Quality.INVALID, np.int8)
    quality[(on_grid > 0) & (on_grid >= gates.survival_invalid_below - _EPS)] = Quality.DEGRADED
    quality[(on_grid > 0) & (on_grid >= gates.survival_degraded_below - _EPS)] = Quality.NORMAL

    sigma = (config.density.smoothing_m or 0.0) / grid.cell_m
    density = np.full_like(mass, np.nan)
    for index in np.flatnonzero(quality != Quality.INVALID):
        values = mass[index]
        if sigma > 0:  # reflection keeps the total
            values = ndimage.gaussian_filter(values, sigma, mode="reflect")
        density[index] = values / values.sum()
    overflow = np.where(surviving - on_grid > _EPS, surviving - on_grid, 0.0)  # not rounding
    return OriginDensity(grid, density, surviving, on_grid, overflow, quality)


@dataclass(frozen=True)
class MassRegion:
    level: float
    enclosed_mass: float  # at least `level`; larger when tied cells are included together
    area_m2: float
    threshold: float  # smallest cell value included
    cells: np.ndarray  # (ny, nx) bool
    geometry: Polygon | MultiPolygon  # WGS84


def mass_region(grid: Grid, density: np.ndarray, level: float) -> MassRegion:
    """All cells at or above the density where the cumulative mass first reaches `level`.

    Tied cells are included together, so the result does not depend on cell order.
    """
    ordered = np.sort(density.ravel())[::-1]
    cumulative = np.cumsum(ordered)
    index = min(int(np.searchsorted(cumulative, level - 1e-9)), ordered.size - 1)
    threshold = ordered[index]
    cells = (density >= threshold * (1 - 1e-9)) & (density > 0)

    boxes = []
    for row in np.flatnonzero(cells.any(axis=1)):  # one box per horizontal run of cells
        edges = np.flatnonzero(np.diff(np.concatenate(([0], cells[row].astype(np.int8), [0]))))
        for first, last in zip(edges[::2], edges[1::2], strict=True):
            boxes.append(shapely.box(
                grid.x0 + first * grid.cell_m, grid.y0 + row * grid.cell_m,
                grid.x0 + last * grid.cell_m, grid.y0 + (row + 1) * grid.cell_m,
            ))
    projected = shapely.segmentize(unary_union(boxes), grid.cell_m)
    transformer = grid.transformer()

    def to_degrees(x, y):
        return transformer.transform(x, y, direction="INVERSE")

    geographic = shapely.make_valid(shapely.transform(projected, to_degrees, interleaved=False))
    parts = [orient(p) for p in shapely.get_parts(geographic) if isinstance(p, Polygon)]
    return MassRegion(
        level=level,
        enclosed_mass=float(density[cells].sum()),
        area_m2=float(cells.sum()) * grid.cell_m**2,
        threshold=float(threshold),
        cells=cells,
        geometry=parts[0] if len(parts) == 1 else MultiPolygon(parts),
    )
