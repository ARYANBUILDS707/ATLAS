"""Conditional forward drift of the observed slick (V3 p12, P1).

The observed slick is seeded at the observation time and transported forward with the same engine,
member uncertainty, land and loss rules as the backtrack. It runs only when the supplied forcing
covers the whole window and domain: 12 h if possible, else 6 h, else it is unavailable. Forcing is
never extrapolated.

With historical fields this is a retrospective simulation. ATLAS cannot verify that a file holds
forecast fields, so nothing here is labelled a forecast of the future. There is no weathering.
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
from atlas_science.preflight import Clearance, PreflightReport, forecast_preflight
from atlas_science.seeding import seed_particles
from atlas_science.transport import TransportResult, simulate
from atlas_science.uncertainty import sample_members

HORIZONS_H = (12, 6)
OUTPUT_STEP_H = 1
KIND = "retrospective_simulation"
SEMANTICS = (
    "Model-conditional drift of the observed slick with the supplied forcing: a retrospective "
    "simulation, not a validated forecast. Mass regions are not probability or confidence regions. "
    "No evaporation, emulsification or other weathering."
)


@dataclass(frozen=True)
class ForecastResult:
    observation_time: datetime
    config: ScientificConfig
    seed: int
    hours: float | None  # None: unavailable
    preflights: tuple[PreflightReport, ...]  # every horizon tried, longest first
    transport: TransportResult | None  # times run forward from the observation
    density: OriginDensity | None
    times: tuple[datetime, ...] = ()  # hourly output times
    regions: tuple[tuple[MassRegion, ...], ...] = ()  # per output time; empty for an invalid one

    @property
    def available(self) -> bool:
        return self.hours is not None

    @property
    def indices(self) -> tuple[int, ...]:
        """Positions of the output times in the transport and density time axis."""
        return () if self.transport is None else tuple(
            self.transport.times.index(t) for t in self.times)


def forecast(
    field: ForcingField,
    slick: Polygon | MultiPolygon,
    observation_time: datetime,
    config: ScientificConfig,
    seed: int,
    *,
    should_cancel: Callable[[], bool] | None = None,
) -> ForecastResult:
    tried = []
    for hours in HORIZONS_H:
        report = forecast_preflight(field, slick, observation_time, config, hours)
        tried.append(report)
        if report.passed:
            break
    else:
        return ForecastResult(observation_time, config, seed, None, tuple(tried), None, None)

    transport = config.transport
    members = sample_members(config, seed, transport.members)
    particles = seed_particles(slick, transport.members, transport.particles_per_member, seed)
    result = simulate(
        Clearance(field, config, report), particles, members, observation_time,
        observation_time + timedelta(hours=hours), seed=seed, should_cancel=should_cancel,
    )
    centre = slick.centroid
    grid = build_grid(centre.x, centre.y, report.required_domain, config.density.grid_cell_m)
    density = compute_density(result, grid, config)
    wanted = {observation_time + timedelta(hours=h)
              for h in range(0, hours + 1, OUTPUT_STEP_H)}
    times = tuple(t for t in result.times if t in wanted)
    regions = tuple(
        () if density.quality[i] == Quality.INVALID else tuple(
            mass_region(grid, density.density[i], level)
            for level in config.density.mass_region_levels
        )
        for i in (result.times.index(t) for t in times)
    )
    return ForecastResult(observation_time, config, seed, hours, tuple(tried), result, density,
                          times, regions)
