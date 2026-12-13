"""Ensemble backtracking of one slick (V3 p7-9).

Review eligibility is a database matter and is enforced by the caller (backend service); this module
enforces the environmental preflight. The lookback horizon is how far the search goes, not an
estimate of the slick's age.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from shapely.geometry import MultiPolygon, Polygon

from atlas_science.config import ScientificConfig
from atlas_science.density import (
    MassRegion,
    OriginDensity,
    Quality,
    build_grid,
    compute_density,
    mass_region,
)
from atlas_science.interfaces import ForcingField
from atlas_science.preflight import PreflightReport, clear
from atlas_science.seeding import seed_particles
from atlas_science.transport import TransportResult, simulate
from atlas_science.uncertainty import sample_members


@dataclass(frozen=True)
class BacktrackResult:
    observation_time: datetime
    config: ScientificConfig
    seed: int
    preflight: PreflightReport
    transport: TransportResult  # times run from the observation backward
    density: OriginDensity
    # For each time slice, the mass regions by level; empty for an invalid slice.
    regions: tuple[tuple[MassRegion, ...], ...]


def backtrack(
    field: ForcingField,
    slick: Polygon | MultiPolygon,
    observation_time: datetime,
    config: ScientificConfig,
    seed: int,
    *,
    should_cancel: Callable[[], bool] | None = None,
) -> BacktrackResult:
    """Raises PreflightFailed if the forcing cannot support the whole run."""
    if config.density.smoothing_m is None:
        raise ValueError("density.smoothing_m must be stated: 0 for none")
    clearance = clear(field, slick, observation_time, config)
    transport_config = config.transport
    members = sample_members(config, seed, transport_config.members)
    particles = seed_particles(
        slick, transport_config.members, transport_config.particles_per_member, seed
    )
    result = simulate(
        clearance, particles, members, observation_time,
        observation_time - timedelta(hours=transport_config.horizon_hours),
        seed=seed, should_cancel=should_cancel,
    )
    centre = slick.centroid
    grid = build_grid(
        centre.x, centre.y, clearance.report.required_domain, config.density.grid_cell_m
    )
    density = compute_density(result, grid, config)
    regions = tuple(
        () if density.quality[i] == Quality.INVALID else tuple(
            mass_region(grid, density.density[i], level)
            for level in config.density.mass_region_levels
        )
        for i in range(len(result.times))
    )
    return BacktrackResult(
        observation_time, config, seed, clearance.report, result, density, regions
    )
