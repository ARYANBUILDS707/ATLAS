"""How decisions are shown to people (D110). Presentation only: stored decisions never change.

A `SUPPORTED_LEADS` decision is always presented as an UNVERIFIED CANDIDATE LEAD, in the API, the
dashboard and the report alike. The methodology's scientific validation FAILED, and it is known to
support a wrong vessel when the source is absent or is not a vessel.
"""

from pydantic import BaseModel, ConfigDict

LEAD_LABEL = "UNVERIFIED CANDIDATE LEAD"
LEAD_NOTICE = (
    "Experimental algorithm output from a methodology whose scientific validation FAILED. It is "
    "not an identification of a responsible vessel or polluter. Known false leads occur when the "
    "source is absent or is not a vessel. Independent verification is required."
)
_TITLES = {"BLOCKED": "Blocked", "UNKNOWN_SOURCE": "Unknown source", "AMBIGUOUS": "Ambiguous",
           "SUPPORTED_LEADS": LEAD_LABEL}


class Presentation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    decision_label: str | None
    lead_label: str = LEAD_LABEL
    notice: str | None
    unverified_candidate_leads: tuple[str, ...]


def present(state: str | None, supported: list[str] | tuple[str, ...]) -> Presentation:
    leads = state == "SUPPORTED_LEADS"
    return Presentation(
        decision_label=None if state is None else _TITLES.get(state, state),
        notice=LEAD_NOTICE if leads else None,
        unverified_candidate_leads=tuple(supported) if leads else (),
    )
