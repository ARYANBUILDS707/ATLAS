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
    point_id: str = ""  # evidence reference


@dataclass(frozen=True)
class SlickRecord:
    geometry: Mapping[str, object]  # GeoJSON Polygon or MultiPolygon
    observed_at: datetime
    source: str


@dataclass(frozen=True)
class MemberEnsemble:
    """Persistent parameters, one value per ensemble member."""

    windage: FloatArray
    bias_u: FloatArray
    bias_v: FloatArray
    diffusivity_m2_s: FloatArray

    def __len__(self) -> int:
        return len(self.windage)


@dataclass(frozen=True)
class Particles:
    """Initial particles. Positions, member and weight stay attached to each particle's index."""

    lon: FloatArray
    lat: FloatArray
    member: NDArray[np.intp]
    weight: FloatArray


@dataclass(frozen=True)
class StepResult:
    lon: FloatArray  # new position, valid only where reason == 0
    lat: FloatArray
    reason: NDArray[np.int8]  # transport.LossReason values
    velocity: FloatArray  # (4, n): current u, v and wind u, v at the new position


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
        forcing: ForcingField,
        lon: FloatArray,
        lat: FloatArray,
        velocity: FloatArray,
        time_s: float,
        dt_s: float,
        windage: FloatArray,
        bias_u: FloatArray,
        bias_v: FloatArray,
        diffusivity: FloatArray,
        normals: FloatArray,
    ) -> StepResult:
        """Advance a batch of valid particles at once. A negative dt_s integrates backward.

        `velocity` is the forcing at the current positions; parameters are per particle;
        `normals` is (2, n) standard normal values.
        """
        ...
