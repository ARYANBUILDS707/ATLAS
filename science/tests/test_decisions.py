import pytest
from pydantic import ValidationError

from atlas_science.decisions import Decision, DecisionState, ReasonCode


def test_states_are_exactly_the_four_approved():
    assert [state.value for state in DecisionState] == [
        "BLOCKED", "UNKNOWN_SOURCE", "AMBIGUOUS", "SUPPORTED_LEADS"]


@pytest.mark.parametrize("state", ["BLOCKED", "UNKNOWN_SOURCE", "AMBIGUOUS"])
def test_non_supported_states_need_a_reason(state):
    with pytest.raises(ValidationError):
        Decision(state=state, degraded=False)


def test_insufficient_evidence_serializes_as_reason_of_unknown_source():
    decision = Decision(
        state=DecisionState.UNKNOWN_SOURCE,
        reason_codes=(ReasonCode.INSUFFICIENT_EVIDENCE,),
        degraded=False,
    )
    assert decision.model_dump(mode="json") == {
        "state": "UNKNOWN_SOURCE",
        "reason_codes": ["INSUFFICIENT_EVIDENCE"],
        "degraded": False,
    }


def test_degraded_result_cannot_be_supported():
    with pytest.raises(ValidationError):
        Decision(state="SUPPORTED_LEADS", degraded=True)
