import uuid
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints

from atlas_api.models import Case, DataMode
from atlas_api.schemas.common import BoundingBox, Contract, UtcDatetime, _no_nul

Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(_no_nul),
]


class CaseCreate(Contract):
    title: Title
    data_mode: DataMode
    observation_time: UtcDatetime
    horizon_hours: Annotated[float, Field(gt=0, le=24)]
    bounding_box: BoundingBox | None = None


class CaseRename(Contract):
    """Only the human-readable title can change; scientific fields never do (D127)."""

    title: Title


class CaseResponse(Contract):
    id: uuid.UUID
    title: str
    data_mode: DataMode
    observation_time: UtcDatetime
    horizon_hours: float
    bounding_box: BoundingBox | None
    created_at: UtcDatetime

    @classmethod
    def from_model(cls, case: Case) -> "CaseResponse":
        box = None
        if case.min_lon is not None:
            box = BoundingBox(
                min_lon=case.min_lon,
                min_lat=case.min_lat,
                max_lon=case.max_lon,
                max_lat=case.max_lat,
            )
        return cls(
            id=case.id,
            title=case.title,
            data_mode=case.data_mode,
            observation_time=case.observation_time,
            horizon_hours=case.horizon_hours,
            bounding_box=box,
            created_at=case.created_at,
        )


class CaseList(Contract):
    items: list[CaseResponse]
    total: int
    limit: int
    offset: int
