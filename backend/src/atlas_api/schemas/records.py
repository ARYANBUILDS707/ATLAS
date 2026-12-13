"""Contracts for records whose endpoints are not implemented yet (see docs/ARCHITECTURE.md).

None of these accepts a file system path: artifact keys are built by the server.
Scores are compatibility indices, not probabilities. None means unavailable, never zero.
"""

import uuid
from typing import Annotated, Literal

from atlas_science.config import ScientificConfig
from atlas_science.decisions import Decision
from pydantic import Field, StrictStr, StringConstraints

from atlas_api.jobs import JobState
from atlas_api.models import AisStatus, AssetKind, CandidateKind, DataMode, ReviewStatus
from atlas_api.schemas.common import (
    BoundingBox,
    Contract,
    Fraction,
    MultiPolygon,
    NonNegative,
    Polygon,
    Position,
    Sha256,
    Text_,
    UtcDatetime,
)

VesselId = Annotated[StrictStr, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class AssetMetadata(Contract):
    kind: AssetKind
    data_mode: DataMode
    sha256: Sha256
    size_bytes: Annotated[int, Field(ge=0)]
    media_type: Text_
    provider: Text_ | None = None
    product_id: Text_ | None = None
    license: Text_ | None = None


class AssetResponse(AssetMetadata):
    id: uuid.UUID
    case_id: uuid.UUID
    created_at: UtcDatetime


class SlickObservation(Contract):
    geometry: Annotated[Polygon | MultiPolygon, Field(discriminator="type")]
    observed_at: UtcDatetime
    source: Text_


class SlickReview(Contract):
    decision: Literal[ReviewStatus.ACCEPTED, ReviewStatus.REJECTED]
    notes: Text_ | None = None


class SlickResponse(SlickObservation):
    id: uuid.UUID
    case_id: uuid.UUID
    version: Annotated[int, Field(gt=0)]
    review_status: ReviewStatus
    review_notes: str | None
    reviewed_at: UtcDatetime | None


class AisObservation(Contract):
    vessel_id: VesselId
    observed_at: UtcDatetime
    position: Position
    sog_knots: NonNegative | None = None
    cog_degrees: Annotated[float, Field(ge=0, lt=360)] | None = None
    source_id: Text_


class AisPointResponse(AisObservation):
    id: uuid.UUID
    status: AisStatus
    position: Position | None  # quarantined rows may have no usable position
    quarantine_reason: str | None


class EnvironmentalProvenance(Contract):
    provider: Text_
    product_id: Text_
    license: Text_
    velocity_units: Literal["m/s"]
    time_start: UtcDatetime
    time_end: UtcDatetime
    bounding_box: BoundingBox
    native_cadence_seconds: Annotated[float, Field(gt=0)]
    grid_spacing_degrees: Annotated[float, Field(gt=0)]
    surface_depth_m: NonNegative | None
    includes_stokes_drift: bool | None  # None: not stated by the provider
    includes_tides: bool | None


class RunMetadata(Contract):
    id: uuid.UUID
    case_id: uuid.UUID
    slick_id: uuid.UUID
    config: ScientificConfig
    config_hash: Sha256
    input_hash: Sha256
    seed: int
    code_commit: str | None
    decision: Decision | None  # None: not computed. Never to be read as UNKNOWN_SOURCE.
    created_at: UtcDatetime


class JobResponse(Contract):
    id: uuid.UUID
    run_id: uuid.UUID
    state: JobState
    stage: str | None
    counters: dict[str, int] | None
    error_code: str | None
    error_message: str | None
    cancel_requested: bool
    attempt: Annotated[int, Field(gt=0)]
    created_at: UtcDatetime
    started_at: UtcDatetime | None
    finished_at: UtcDatetime | None


class OriginSliceMetadata(Contract):
    timestamp: UtcDatetime
    survival_fraction: Fraction
    quality: Literal["normal", "degraded", "invalid"]
    grid_cell_m: Annotated[float, Field(gt=0)]


class CandidateEvidence(Contract):
    id: uuid.UUID
    run_id: uuid.UUID
    kind: CandidateKind
    vessel_id: VesselId | None
    installation_ref: str | None
    peak_fit: Fraction | None
    support_fit: Fraction | None
    preliminary_score: Fraction | None
    forward_median_iou: Fraction | None
    final_score: Fraction | None
    peak_time: UtcDatetime | None
    local_coverage: Fraction | None
    global_coverage: Fraction | None
    eligible_bins: Annotated[int, Field(ge=0)] | None
    total_bins: Annotated[int, Field(ge=0)] | None
