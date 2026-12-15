"""The validation status published alongside, never inside, a run's decision (Q15)."""

import pytest
from pydantic import ValidationError

from atlas_science.validation import (
    METHODOLOGY_ID,
    MvpAcceptance,
    ScientificValidation,
    validation_status,
)


def test_the_current_methodology_has_failed_validation():
    status = validation_status(METHODOLOGY_ID)
    assert status.scientific_validation == ScientificValidation.FAILED
    assert status.mvp_acceptance == MvpAcceptance.NOT_MET
    assert status.failed_criteria == ("F03", "F07", "AC09")
    assert {limit.code for limit in status.limitations} == {
        "KNOWN_FALSE_SUPPORTED_LEAD", "NO_CORRECT_SUPPORTED_LEAD", "OVERLAPPING_IOU_RANGES",
        "SHARED_MODEL_CONSISTENCY", "SMALL_SLICK_RASTERIZATION",
        "HELD_OUT_FALSE_SUPPORTED_LEADS", "SEED_SENSITIVITY"}


@pytest.mark.parametrize("methodology", [None, "atlas-v3/config-1.2", "something-later"])
def test_an_unassessed_methodology_is_never_reported_as_validated(methodology):
    status = validation_status(methodology)
    assert status.scientific_validation == ScientificValidation.NOT_ASSESSED
    assert status.mvp_acceptance == MvpAcceptance.NOT_MET


def test_a_supported_lead_is_always_presented_as_experimental():
    for methodology in (METHODOLOGY_ID, None):
        label = validation_status(methodology).supported_leads_label
        assert "Experimental" in label and "not a reliable identification" in label
    with pytest.raises(ValidationError):
        validation_status(METHODOLOGY_ID).scientific_validation = "PASSED"
