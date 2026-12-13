import uuid
from typing import Annotated, Literal

from atlas_science.geometry import SlickMetrics
from pydantic import BaseModel, ConfigDict, Field

from atlas_api.models import DataMode
from atlas_api.schemas.common import Contract, Sha256, Text_, UtcDatetime
from atlas_api.schemas.records import SlickResponse, SlickReview


class SlickProperties(BaseModel):
    """Required properties of an uploaded Feature. Others stay in the stored original."""

    model_config = ConfigDict(extra="ignore")

    observed_at: UtcDatetime
    source: Text_
    crs: Literal["EPSG:4326", "OGC:CRS84"] = "EPSG:4326"  # GeoJSON is WGS84 by definition


class SlickDetail(SlickResponse):
    asset_id: uuid.UUID
    data_mode: DataMode
    sha256: Sha256
    provider: str | None
    product_id: str | None
    license: str | None
    metrics: SlickMetrics | None
    created_at: UtcDatetime


class SlickList(Contract):
    items: list[SlickDetail]
    total: Annotated[int, Field(ge=0)]
    limit: int
    offset: int


class ReviewRequest(SlickReview):
    slick_id: uuid.UUID
