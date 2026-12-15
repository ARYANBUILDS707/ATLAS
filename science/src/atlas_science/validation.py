"""Whether a methodology's scientific output has been validated (Q15, D79).

Kept apart from the decision: a run records only its `methodology_id`, and the API, dashboard and
evidence reports look the status up when they present it. Stored decisions are never rewritten.
A new or changed methodology takes a new ID and is NOT_ASSESSED until evaluated.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

METHODOLOGY_ID = "atlas-v3/config-1.2/rules-c18"

SUPPORTED_LEADS_LABEL = (
    "Experimental algorithm output: not a reliable identification of a responsible vessel."
)


class ScientificValidation(StrEnum):
    NOT_ASSESSED = "NOT_ASSESSED"
    FAILED = "FAILED"


class MvpAcceptance(StrEnum):
    NOT_MET = "NOT_MET"


class Limitation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    statement: str


class ValidationStatus(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    methodology_id: str | None
    scientific_validation: ScientificValidation
    mvp_acceptance: MvpAcceptance
    failed_criteria: tuple[str, ...]
    limitations: tuple[Limitation, ...]
    supported_leads_label: str = SUPPORTED_LEADS_LABEL


_LIMITATIONS = tuple(Limitation(code=code, statement=statement) for code, statement in (
    ("KNOWN_FALSE_SUPPORTED_LEAD",
     "With the true source absent, a wrong-time vessel was reported as a supported lead."),
    ("NO_CORRECT_SUPPORTED_LEAD",
     "No development case produced a supported lead on its true source."),
    ("OVERLAPPING_IOU_RANGES",
     "Forward IoU ranges of true sources and other vessels overlap."),
    ("SHARED_MODEL_CONSISTENCY",
     "Forward testing reuses the backtracking transport model and is not independent "
     "verification."),
    ("HELD_OUT_FALSE_SUPPORTED_LEADS",
     "Held-out evaluation: 3 of 16 synthetic cases produced a false supported lead, including "
     "both non-vessel cases; 1 of 9 source-present cases produced a correct one."),
    ("SEED_SENSITIVITY",
     "On development cases, changing only the random seed changed the decision in 3 or 4 of 9 "
     "runs."),
    ("SMALL_SLICK_RASTERIZATION",
     "A slick containing no 1 km cell centre cannot be forward tested."),
))

_STATUS = {
    METHODOLOGY_ID: ValidationStatus(
        methodology_id=METHODOLOGY_ID,
        scientific_validation=ScientificValidation.FAILED,
        mvp_acceptance=MvpAcceptance.NOT_MET,
        failed_criteria=("F03", "F07", "AC09"),
        limitations=_LIMITATIONS,
    )
}


def validation_status(methodology_id: str | None) -> ValidationStatus:
    """The recorded status; anything unrecorded is NOT_ASSESSED and never accepted."""
    return _STATUS.get(methodology_id) or ValidationStatus(
        methodology_id=methodology_id,
        scientific_validation=ScientificValidation.NOT_ASSESSED,
        mvp_acceptance=MvpAcceptance.NOT_MET,
        failed_criteria=(),
        limitations=(),
    )
