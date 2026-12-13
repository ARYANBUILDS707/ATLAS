"""Scientific decision vocabulary (amendment A07, C02, C06). Independent of job execution state."""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator


class DecisionState(StrEnum):
    BLOCKED = "BLOCKED"
    UNKNOWN_SOURCE = "UNKNOWN_SOURCE"
    AMBIGUOUS = "AMBIGUOUS"
    SUPPORTED_LEADS = "SUPPORTED_LEADS"


class ReasonCode(StrEnum):
    # BLOCKED
    INVALID_INPUT = "INVALID_INPUT"
    INVALID_FORCING = "INVALID_FORCING"
    # UNKNOWN_SOURCE
    NO_USABLE_CANDIDATE = "NO_USABLE_CANDIDATE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    INSUFFICIENT_TEMPORAL_COVERAGE = "INSUFFICIENT_TEMPORAL_COVERAGE"
    NO_VALID_SLICE = "NO_VALID_SLICE"
    DEGRADED_EVIDENCE = "DEGRADED_EVIDENCE"
    # AMBIGUOUS
    TOP_SCORES_WITHIN_MARGIN = "TOP_SCORES_WITHIN_MARGIN"
    RANK_FLIP = "RANK_FLIP"
    ELIGIBILITY_INSTABILITY = "ELIGIBILITY_INSTABILITY"
    PLAUSIBLE_UNTESTED_ALTERNATIVE = "PLAUSIBLE_UNTESTED_ALTERNATIVE"


class Decision(BaseModel):
    """A computed outcome. An uncomputed decision is represented by the absence of this object."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: DecisionState
    reason_codes: tuple[ReasonCode, ...] = ()
    degraded: bool

    @model_validator(mode="after")
    def reasons_required(self) -> Self:
        if self.state is not DecisionState.SUPPORTED_LEADS and not self.reason_codes:
            raise ValueError(f"{self.state} requires at least one reason code")
        if self.state is DecisionState.SUPPORTED_LEADS and self.degraded:
            raise ValueError("a degraded result cannot give SUPPORTED_LEADS")
        return self
