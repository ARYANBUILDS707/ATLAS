"""Decision rules. Forward evidence here is SYNTHETIC TEST INPUT, not a result of any simulation."""

import pytest
from conftest import WHEN

from atlas_science.config import ScientificConfig
from atlas_science.decision import ForwardEvidence, decide
from atlas_science.decisions import DecisionState, ReasonCode
from atlas_science.ranking import (
    Exclusion,
    PreliminaryRanking,
    PreliminaryStatus,
    Score,
    Selection,
    Variant,
    VariantChange,
)


@pytest.fixture
def config(config_data) -> ScientificConfig:
    return ScientificConfig.model_validate(config_data)


def score(vessel, r0, exclusions=()) -> Score:
    return Score(
        vessel_id=vessel, peak_fit=r0, support_fit=r0, preliminary_score=r0, peak_time=WHEN,
        support_bins=3, window_bins=5, missing_fraction=0.4, isolated=False,
        min_support_survival=1.0, local_coverage=1.0, exclusions=exclusions, support_evidence=())


def ranking(*scores, shortlisted=None, untested=(), variants=(), flip=False, unstable=False,
            status=PreliminaryStatus.AWAITING_FORWARD_TEST, degraded=0) -> PreliminaryRanking:
    chosen = tuple(s.vessel_id for s in scores if not s.exclusions) if shortlisted is None else (
        shortlisted)
    return PreliminaryRanking(
        status=status, scores=scores,
        selection={s.vessel_id: Selection.SHORTLISTED for s in scores}, shortlist=chosen,
        cutoff=None, plausible_untested=untested, variants=variants, rank_flip=flip,
        eligibility_instability=unstable,
        usable_bins=13 - degraded, total_bins=13, degraded_bins=degraded)


def forward(valid=4, best=True, **values) -> dict[str, ForwardEvidence]:
    return {
        vessel: ForwardEvidence(vessel_id=vessel, forward_median_iou=value,
                                scheduled_hypotheses=4, valid_hypotheses=valid,
                                best_hypothesis_valid=best)
        for vessel, value in values.items()
    }


def check(outcome, state, *reasons):
    assert outcome.decision.state == state
    assert set(reasons) <= set(outcome.decision.reason_codes)


def test_no_supported_lead_without_forward_evidence(config):
    clear = ranking(score("a", 0.95), score("b", 0.3))
    assert decide(clear, None, config) is None
    assert decide(clear, {}, config) is None
    assert decide(clear, forward(a=0.9), config).decision.state != DecisionState.SUPPORTED_LEADS


def test_supported_lead_only_when_every_gate_passes(config):
    outcome = decide(ranking(score("a", 0.9), score("b", 0.3)), forward(a=0.6, b=0.2), config)
    check(outcome, DecisionState.SUPPORTED_LEADS)
    assert outcome.supported == ("a",) and not outcome.decision.degraded
    assert outcome.final_scores == {"a": pytest.approx(0.6 * 0.9 + 0.4 * 0.6),
                                    "b": pytest.approx(0.6 * 0.3 + 0.4 * 0.2)}


def test_blocked_outranks_everything(config):
    outcome = decide(ranking(score("a", 0.9)), forward(a=0.9), config,
                     blocked=(ReasonCode.INVALID_FORCING,))
    check(outcome, DecisionState.BLOCKED, ReasonCode.INVALID_FORCING)


@pytest.mark.parametrize(
    ("scores", "reason"),
    [
        ((), ReasonCode.NO_USABLE_CANDIDATE),
        ((score("a", 0.1, (Exclusion.R0_BELOW_MINIMUM,)),), ReasonCode.INSUFFICIENT_EVIDENCE),
        ((score("a", 0.9, (Exclusion.SUPPORT_SURVIVAL_DEGRADED,)),), ReasonCode.DEGRADED_EVIDENCE),
    ],
)
def test_abstention_without_eligible_candidates(config, scores, reason):
    outcome = decide(ranking(*scores, status=PreliminaryStatus.NO_ELIGIBLE_CANDIDATE), None,
                     config)
    check(outcome, DecisionState.UNKNOWN_SOURCE, reason)


def test_insufficient_temporal_coverage(config):
    outcome = decide(ranking(score("a", 0.9), degraded=13,
                             status=PreliminaryStatus.INSUFFICIENT_TEMPORAL_COVERAGE),
                     forward(a=0.9), config)
    check(outcome, DecisionState.UNKNOWN_SOURCE, ReasonCode.INSUFFICIENT_TEMPORAL_COVERAGE)


def test_weak_or_invalid_forward_evidence_abstains(config):
    one = ranking(score("a", 0.9))
    check(decide(one, forward(a=0.09), config), DecisionState.UNKNOWN_SOURCE,
          ReasonCode.INSUFFICIENT_EVIDENCE)
    assert decide(one, forward(a=0.1), config).decision.state == DecisionState.SUPPORTED_LEADS
    for invalid in (forward(valid=1, a=0.9), forward(best=False, a=0.9), forward(a=None)):
        outcome = decide(one, invalid, config)  # a degraded sole leader is never supported
        check(outcome, DecisionState.UNKNOWN_SOURCE, ReasonCode.INSUFFICIENT_EVIDENCE)
        assert outcome.decision.degraded and not outcome.supported


def test_close_scores_are_ambiguous(config):
    outcome = decide(ranking(score("a", 0.8), score("b", 0.75)), forward(a=0.5, b=0.5), config)
    check(outcome, DecisionState.AMBIGUOUS, ReasonCode.TOP_SCORES_WITHIN_MARGIN)
    assert not outcome.supported


def test_untested_alternatives_are_ambiguous_and_never_scored_zero(config):
    outcome = decide(ranking(score("a", 0.9), score("b", 0.8)), forward(a=0.9), config)
    check(outcome, DecisionState.AMBIGUOUS, ReasonCode.PLAUSIBLE_UNTESTED_ALTERNATIVE)
    assert set(outcome.final_scores) == {"a"}  # no final score is invented for b
    check(decide(ranking(score("a", 0.9), untested=("z",)), forward(a=0.9), config),
          DecisionState.AMBIGUOUS, ReasonCode.PLAUSIBLE_UNTESTED_ALTERNATIVE)


def test_candidates_plausible_only_under_a_variant(config):
    outcome = decide(ranking(shortlisted=(), untested=("z",), unstable=True), None, config)
    check(outcome, DecisionState.AMBIGUOUS, ReasonCode.PLAUSIBLE_UNTESTED_ALTERNATIVE,
          ReasonCode.ELIGIBILITY_INSTABILITY)
    assert ReasonCode.RANK_FLIP not in outcome.decision.reason_codes


def test_preliminary_rank_flip_is_kept(config):
    outcome = decide(ranking(score("a", 0.9), score("b", 0.3), flip=True),
                     forward(a=0.9, b=0.1), config)
    check(outcome, DecisionState.AMBIGUOUS, ReasonCode.RANK_FLIP)


def test_final_weight_sensitivity_detects_a_flip(config):
    # At 0.6/0.4: a=0.66, b=0.54. At 0.4/0.6: a=0.54, b=0.56, so the leader changes.
    outcome = decide(ranking(score("a", 0.9), score("b", 0.5)), forward(a=0.3, b=0.6), config)
    assert outcome.final_scores["a"] - outcome.final_scores["b"] > 0.1
    check(outcome, DecisionState.AMBIGUOUS, ReasonCode.RANK_FLIP)


def test_final_radius_sensitivity_detects_a_flip(config):
    variant = Variant(name="tolerance_2000_m", scores=(score("a", 0.2), score("b", 0.9)),
                      shortlist=("b",), leader="b", change=VariantChange.RANK_FLIP)
    outcome = decide(ranking(score("a", 0.9), score("b", 0.3), variants=(variant,)),
                     forward(a=0.5, b=0.5), config)
    check(outcome, DecisionState.AMBIGUOUS, ReasonCode.RANK_FLIP)


@pytest.mark.parametrize(("a", "b"), [(1.0, 0.0), (0.9, 0.2)])
def test_strong_forward_evidence_does_not_erase_eligibility_instability(config, a, b):
    stable = ranking(score("a", 0.95), score("b", 0.3))
    assert decide(stable, forward(a=a, b=b), config).decision.state == DecisionState.SUPPORTED_LEADS
    unstable = ranking(score("a", 0.95), score("b", 0.3), unstable=True)
    outcome = decide(unstable, forward(a=a, b=b), config)
    check(outcome, DecisionState.AMBIGUOUS, ReasonCode.ELIGIBILITY_INSTABILITY)
    assert ReasonCode.RANK_FLIP not in outcome.decision.reason_codes and not outcome.supported


def test_flip_and_instability_are_reported_separately_and_together(config):
    both = ranking(score("a", 0.95), score("b", 0.3), flip=True, unstable=True)
    check(decide(both, forward(a=0.9, b=0.1), config), DecisionState.AMBIGUOUS,
          ReasonCode.RANK_FLIP, ReasonCode.ELIGIBILITY_INSTABILITY)


def test_higher_states_still_take_precedence_over_instability(config):
    unstable = ranking(score("a", 0.9), unstable=True, flip=True)
    check(decide(unstable, forward(a=0.05), config), DecisionState.UNKNOWN_SOURCE,
          ReasonCode.INSUFFICIENT_EVIDENCE)
    assert decide(unstable, None, config) is None


def test_no_eligible_tested_vessel_at_a_radius_is_instability_not_a_flip(config):
    excluded = (Exclusion.R0_BELOW_MINIMUM,)
    variant = Variant(name="tolerance_500_m", scores=(score("a", 0.0, excluded),),
                      shortlist=(), leader=None, change=VariantChange.ELIGIBILITY_INSTABILITY)
    outcome = decide(ranking(score("a", 0.9), variants=(variant,)), forward(a=0.9), config)
    check(outcome, DecisionState.AMBIGUOUS, ReasonCode.ELIGIBILITY_INSTABILITY)
    assert ReasonCode.RANK_FLIP not in outcome.decision.reason_codes


def test_an_ineligible_vessel_cannot_flip_the_final_ranking(config):
    # At the other radius b would lead on score but fails a gate there, so it is not a leader.
    variant = Variant(
        name="tolerance_2000_m",
        scores=(score("a", 0.9), score("b", 1.0, (Exclusion.TOO_FEW_SUPPORT_BINS,))),
        shortlist=("a",), leader="a", change=VariantChange.NONE)
    outcome = decide(ranking(score("a", 0.9), score("b", 0.3), variants=(variant,)),
                     forward(a=0.6, b=0.2), config)
    assert outcome.decision.state == DecisionState.SUPPORTED_LEADS
