"""Run and job contracts. Scores are compatibility indices, not probabilities."""

import uuid
from typing import Annotated

from atlas_science.config import ScientificConfig
from atlas_science.decisions import Decision
from atlas_science.presentation import Presentation
from atlas_science.validation import ValidationStatus
from pydantic import Field, StrictInt

from atlas_api.models import AssetKind, DataMode
from atlas_api.schemas.common import Contract, Sha256, UtcDatetime
from atlas_api.schemas.records import JobResponse


class RunCreate(Contract):
    """Only the horizon and the seed are chosen by the caller; the methodology is fixed."""

    slick_id: uuid.UUID
    forcing_asset_id: uuid.UUID
    seed: Annotated[StrictInt, Field(ge=0, lt=2**63)]
    horizon_hours: Annotated[float, Field(gt=0, le=24)] | None = None  # default: the case horizon


class RunAccepted(Contract):
    run_id: uuid.UUID
    job_id: uuid.UUID


class ArtifactInfo(Contract):
    name: str
    sha256: Sha256
    bytes: int


class RunResponse(Contract):
    """Execution, decision and methodology validation are separate; none implies another.

    `decision`, `quality` and `artifacts` stay empty until the job has SUCCEEDED.
    """

    id: uuid.UUID
    case_id: uuid.UUID
    slick_id: uuid.UUID
    created_at: UtcDatetime
    job: JobResponse
    config: ScientificConfig
    config_hash: Sha256
    input_hash: Sha256
    input_snapshot: dict
    seed: int
    code_commit: str | None
    dependency_versions: dict[str, str] | None
    methodology_id: str | None
    decision: Decision | None
    decided_at: UtcDatetime | None
    quality: dict | None
    supported: list[str]
    presentation: Presentation  # SUPPORTED_LEADS is shown as an UNVERIFIED CANDIDATE LEAD
    artifacts: list[ArtifactInfo]
    validation: ValidationStatus


class RunItem(Contract):
    run_id: uuid.UUID
    created_at: UtcDatetime
    seed: int
    horizon_hours: float
    job: JobResponse
    decision: Decision | None


class RunList(Contract):
    items: list[RunItem]
    total: int
    limit: int
    offset: int


class AssetItem(Contract):
    id: uuid.UUID
    kind: AssetKind
    data_mode: DataMode
    sha256: Sha256
    size_bytes: int
    media_type: str
    provider: str | None
    product_id: str | None
    license: str | None
    coverage: dict | None
    transforms: list | None
    created_at: UtcDatetime


class AssetList(Contract):
    items: list[AssetItem]
    total: int
    limit: int
    offset: int
