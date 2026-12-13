import uuid
from typing import Literal

from atlas_science.config import ScientificConfig
from atlas_science.forcing import ForcingSummary
from atlas_science.preflight import PreflightReport

from atlas_api.models import DataMode, ReviewStatus
from atlas_api.schemas.common import Contract, Sha256, UtcDatetime


class ForcingAssetDetail(Contract):
    id: uuid.UUID
    case_id: uuid.UUID
    kind: Literal["forcing_nc"]
    data_mode: DataMode
    sha256: Sha256
    size_bytes: int
    media_type: str
    provider: str
    product_id: str
    license: str
    coverage: ForcingSummary
    created_at: UtcDatetime


class PreflightRequest(Contract):
    slick_id: uuid.UUID
    forcing_asset_id: uuid.UUID
    config: ScientificConfig


class PreflightResponse(Contract):
    """A check only: no run is created and no decision is produced."""

    case_id: uuid.UUID
    slick_id: uuid.UUID
    slick_review_status: ReviewStatus
    forcing_asset_id: uuid.UUID
    forcing_sha256: Sha256
    config_hash: Sha256
    report: PreflightReport
