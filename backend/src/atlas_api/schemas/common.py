"""Shared contract types. Units are part of field names; coordinates are WGS84 lon/lat degrees."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
NonNegative = Annotated[float, Field(ge=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


Text_ = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    AfterValidator(_no_nul),
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, from_attributes=True)


class BoundingBox(Contract):
    """Antimeridian-crossing boxes are unsupported (V3 p6)."""

    min_lon: Longitude
    min_lat: Latitude
    max_lon: Longitude
    max_lat: Latitude

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.min_lon >= self.max_lon or self.min_lat >= self.max_lat:
            raise ValueError("minimum must be less than maximum on both axes")
        return self


class Position(Contract):
    lon: Longitude
    lat: Latitude


Ring = Annotated[list[tuple[Longitude, Latitude]], Field(min_length=4)]


def _closed(rings: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    if any(ring[0] != ring[-1] for ring in rings):
        raise ValueError("every ring must be closed")
    return rings


Rings = Annotated[list[Ring], Field(min_length=1), AfterValidator(_closed)]


class Polygon(Contract):
    type: Literal["Polygon"]
    coordinates: Rings


class MultiPolygon(Contract):
    type: Literal["MultiPolygon"]
    coordinates: Annotated[list[Rings], Field(min_length=1)]


class ErrorDetail(Contract):
    field: str
    message: str


class ErrorBody(Contract):
    code: Literal[
        "validation_error",
        "not_found",
        "conflict",
        "database_unavailable",
        "internal_error",
        "invalid_geometry",
        "invalid_forcing",
        "payload_too_large",
        "unsupported_media_type",
        "run_refused",
        "preflight_failed",
        "result_unavailable",
        "queue_full",
    ]
    message: str
    details: list[ErrorDetail] = []


class ApiError(Contract):
    error: ErrorBody
