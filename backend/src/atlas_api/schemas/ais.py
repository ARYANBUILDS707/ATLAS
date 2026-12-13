import uuid
from typing import Literal

from atlas_api.models import DataMode
from atlas_api.schemas.common import Contract, Sha256, UtcDatetime


class RejectedRow(Contract):
    line: int
    reason: str


class AisIntakeSummary(Contract):
    rows: int
    accepted: int
    duplicate: int
    quarantined: int
    rejected: int  # no usable vessel ID, time or source: only in the stored file
    relabelled: int  # earlier accepted observations now quarantined as conflicting
    vessels: int
    time_start: UtcDatetime | None
    time_end: UtcDatetime | None
    rejected_rows: list[RejectedRow]  # the first 100


class AisAssetDetail(Contract):
    id: uuid.UUID
    case_id: uuid.UUID
    kind: Literal["ais_csv"]
    data_mode: DataMode
    sha256: Sha256
    size_bytes: int
    media_type: str
    provider: str | None
    product_id: str | None
    license: str | None
    summary: AisIntakeSummary
    created_at: UtcDatetime
