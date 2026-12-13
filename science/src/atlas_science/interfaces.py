"""Replaceable inputs and drift model used by upcoming modules. No implementations yet.

All times are timezone-aware UTC, coordinates WGS84 degrees, velocities metres per second.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
BoolArray = NDArray[np.bool_]


@dataclass(frozen=True)
class Domain:
    """Space and time window. Antimeridian and polar domains are unsupported (V3 p6)."""

    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float
    start: datetime
    end: datetime


@dataclass(frozen=True)
class ForcingField:
    """Gridded surface forcing. Velocity arrays are (time, lat, lon); NaN marks missing data and
    land. Coordinates ascend. water_mask is (lat, lon); valid_mask is (time, lat, lon).
    """

    times: Sequence[datetime]
    lats: FloatArray
    lons: FloatArray
    u_current: FloatArray
    v_current: FloatArray
    u_wind: FloatArray
    v_wind: FloatArray
    water_mask: BoolArray
    valid_mask: BoolArray
    provenance: Mapping[str, object]


@dataclass(frozen=True)
class AisRecord:
    vessel_id: str
    observed_at: datetime
    lon: float
    lat: float
    sog_knots: float | None
    cog_degrees: float | None
    source_id: str


@dataclass(frozen=True)
class SlickRecord:
    geometry: Mapping[str, object]  # GeoJSON Polygon or MultiPolygon
    observed_at: datetime
    source: str


@dataclass(frozen=True)
class MemberParameters:
    windage: float
    current_bias_u: float
    current_bias_v: float
    diffusivity_m2_s: float


@dataclass(frozen=True)
class ParticleState:
    lon: FloatArray
    lat: FloatArray
    alive: BoolArray  # lost particles stay lost


class EnvironmentalProvider(Protocol):
    def load(self, domain: Domain) -> ForcingField: ...


class AisProvider(Protocol):
    def records(self, domain: Domain) -> Sequence[AisRecord]:
        """Include the bracketing records just outside the time window (V3 p10)."""
        ...


class SlickProvider(Protocol):
    def slicks(self) -> Sequence[SlickRecord]: ...


class DriftModel(Protocol):
    def step(
        self,
        state: ParticleState,
        time: datetime,
        dt_s: float,
        forcing: ForcingField,
        member: MemberParameters,
        rng: np.random.Generator,
    ) -> ParticleState:
        """Advance all particles at once. A negative dt_s integrates backward."""
        ...
