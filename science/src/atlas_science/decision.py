"""Decision rules (V3 p11, amendment A07/C06). Precedence:

    BLOCKED > UNKNOWN_SOURCE > AMBIGUOUS > SUPPORTED_LEADS

A supported lead needs valid forward evidence; without it the decision is either an abstention that
forward testing cannot change, or nothing at all (pending). A supported lead is a lead to
investigate, not an identified polluter. Candidate-specific forward consistency shares the
transport model and is not independent verification. An unknown source is always possible.
"""

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict

from atlas_science.config import ScientificConfig
from atlas_science.decisions import Decision, DecisionState, ReasonCode
from atlas_science.ranking import (
    PEAK_ONLY,
    Exclusion,
    PreliminaryRanking,
    PreliminaryStatus,
    VariantChange,
    variant_change,
)

_EPS = 1e-12


class ForwardEvidence(BaseModel):
    """What M3.2 reports for one tested candidate."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    vessel_id: str
    forward_median_iou: float | None
    scheduled_hypotheses: int
    valid_hypotheses: int
    best_hypothesis_valid: bool

    @property
    def usable(self) -> bool:
        """At least half the scheduled hypotheses valid, including the best (p10)."""
        return (
            self.forward_median_iou is not None
            and self.best_hypothesis_valid
            and self.scheduled_hypotheses > 0
            and 2 * self.valid_hypotheses >= self.scheduled_hypotheses
        )


class Outcome(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    decision: Decision
    supported: tuple[str, ...] = ()
    final_scores: dict[str, float] = {}  # tested candidates only


def _outcome(state, reasons, degraded, supported=(), final=None) -> Outcome:
    return Outcome(
        decision=Decision(state=state, reason_codes=tuple(reasons), degraded=degraded),
        supported=tuple(supported),
        final_scores=final or {},
    )


def _abstention_reasons(ranking: PreliminaryRanking) -> list[ReasonCode]:
    if not any(s.peak_fit for s in ranking.scores):
        return [ReasonCode.NO_USABLE_CANDIDATE]
    survival = {Exclusion.SUPPORT_SURVIVAL_DEGRADED}
    if any(set(s.exclusions) == survival for s in ranking.scores):
        return [ReasonCode.DEGRADED_EVIDENCE]
    return [ReasonCode.INSUFFICIENT_EVIDENCE]


def _leader(scores: Mapping[str, float]) -> str:
    return min(scores, key=lambda v: (-scores[v], v))


def _final_changes(ranking, tested, forward, config, leader) -> set[VariantChange]:
    """How the leader changes across every final weight pair and tolerance radius.

    Only tested candidates are compared, and in each radius only those eligible there.
    """
    changes = set()
    radii = [ranking.scores] + [v.scores for v in ranking.variants if v.name != PEAK_ONLY]
    for scores in radii:
        eligible = {s.vessel_id: s.preliminary_score for s in scores if not s.exclusions}
        for weight_r0, weight_f in config.sensitivity.final_weight_pairs:
            final = {
                v: weight_r0 * eligible[v] + weight_f * forward[v].forward_median_iou
                for v in tested
                if v in eligible
            }
            changes.add(variant_change(leader, _leader(final) if final else None))
    return changes


def _sensitivity_reasons(ranking, final_changes=frozenset()) -> list[ReasonCode]:
    """Forward evidence never removes an instability found in the preliminary variants."""
    reasons = []
    if ranking.rank_flip or VariantChange.RANK_FLIP in final_changes:
        reasons.append(ReasonCode.RANK_FLIP)
    if ranking.eligibility_instability or (
        VariantChange.ELIGIBILITY_INSTABILITY in final_changes
    ):
        reasons.append(ReasonCode.ELIGIBILITY_INSTABILITY)
    return reasons


def decide(
    ranking: PreliminaryRanking,
    forward: Mapping[str, ForwardEvidence] | None,
    config: ScientificConfig,
    blocked: tuple[ReasonCode, ...] = (),
) -> Outcome | None:
    """The decision, or None while forward testing is still needed."""
    degraded = ranking.degraded_bins > 0
    if blocked:
        return _outcome(DecisionState.BLOCKED, blocked, degraded)
    if ranking.status == PreliminaryStatus.INSUFFICIENT_TEMPORAL_COVERAGE:
        reasons = [ReasonCode.INSUFFICIENT_TEMPORAL_COVERAGE]
        if ranking.usable_bins == 0:
            reasons.append(ReasonCode.NO_VALID_SLICE)
        return _outcome(DecisionState.UNKNOWN_SOURCE, reasons, True)
    if ranking.status == PreliminaryStatus.NO_ELIGIBLE_CANDIDATE:
        return _outcome(DecisionState.UNKNOWN_SOURCE, _abstention_reasons(ranking), degraded)
    if not ranking.shortlist:  # plausible only under a sensitivity variant
        return _outcome(
            DecisionState.AMBIGUOUS,
            [*_sensitivity_reasons(ranking), ReasonCode.PLAUSIBLE_UNTESTED_ALTERNATIVE], degraded)

    forward = forward or {}
    attempted = [v for v in ranking.shortlist if v in forward]
    untested = [v for v in ranking.shortlist if v not in forward]
    tested = [v for v in attempted if forward[v].usable]
    if not tested:
        if untested:
            return None
        return _outcome(DecisionState.UNKNOWN_SOURCE, [ReasonCode.INSUFFICIENT_EVIDENCE], True)

    scores = {s.vessel_id: s.preliminary_score for s in ranking.scores}
    scoring = config.scoring
    final = {
        v: scoring.preliminary_weight * scores[v]
        + scoring.forward_weight * forward[v].forward_median_iou
        for v in tested
    }
    leader = _leader(final)
    gates = config.gates
    if (scores[leader] < gates.min_preliminary_score - _EPS
            or forward[leader].forward_median_iou < gates.min_forward_score - _EPS):
        return _outcome(
            DecisionState.UNKNOWN_SOURCE, [ReasonCode.INSUFFICIENT_EVIDENCE], degraded,
            final=final)

    reasons = []
    ordered = sorted(final.values(), reverse=True)
    if len(ordered) > 1 and ordered[0] - ordered[1] <= gates.ambiguity_margin + _EPS:
        reasons.append(ReasonCode.TOP_SCORES_WITHIN_MARGIN)
    reasons += _sensitivity_reasons(
        ranking, _final_changes(ranking, tested, forward, config, leader))
    if ranking.plausible_untested or len(tested) < len(ranking.shortlist):
        reasons.append(ReasonCode.PLAUSIBLE_UNTESTED_ALTERNATIVE)
    if reasons:
        return _outcome(DecisionState.AMBIGUOUS, reasons, degraded, final=final)
    return _outcome(DecisionState.SUPPORTED_LEADS, [], False, [leader], final)
