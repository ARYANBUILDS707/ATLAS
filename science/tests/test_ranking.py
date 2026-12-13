"""L, S, R0, gates, shortlist and sensitivity. All inputs are synthetic test records."""

from datetime import timedelta

import pytest
from conftest import WHEN
from test_matching import TIMES, origin, report

from atlas_science.config import ScientificConfig
from atlas_science.density import Quality
from atlas_science.matching import correlate
from atlas_science.ranking import (
    Exclusion,
    PreliminaryStatus,
    Score,
    Selection,
    VariantChange,
    preliminary_ranking,
    score_series,
    shortlist,
    variant_change,
)

SERIES = tuple(sorted(TIMES))  # 13 slices, 10 minutes apart, ascending


@pytest.fixture
def config(config_data) -> ScientificConfig:
    return ScientificConfig.model_validate(config_data)


def score(config, fits, available=None, eligible=None, survival=None, vessel="v") -> Score:
    n = len(SERIES)
    values = [None] * n
    for index, value in fits.items():
        values[index] = value
    return score_series(
        vessel, SERIES, values,
        available if available is not None else [True] * n,
        eligible if eligible is not None else [True] * n,
        survival if survival is not None else [1.0] * n,
        [(f"p{i}",) for i in range(n)],
        config,
    )


def test_exact_l_s_and_r0(config):
    result = score(config, {4: 0.2, 5: 0.5, 6: 0.9, 7: 0.6, 8: 0.1, 9: 0.8})
    # Peak at index 6; bins 4..8 are within +/-20 minutes, peak included.
    assert result.peak_fit == 0.9
    assert result.support_fit == pytest.approx((0.2 + 0.5 + 0.9 + 0.6 + 0.1) / 5)
    assert result.preliminary_score == pytest.approx(0.75 * 0.9 + 0.25 * result.support_fit)
    assert result.peak_time == SERIES[6]
    assert (result.support_bins, result.window_bins, result.missing_fraction) == (5, 5, 0)
    assert result.support_evidence == ("p4", "p5", "p6", "p7", "p8") and not result.exclusions


def test_peak_ties_take_the_earliest_time(config):
    result = score(config, {2: 0.7, 9: 0.7, 10: 0.1})
    assert result.peak_time == SERIES[2]


def test_missing_is_not_zero(config):
    missing = score(config, {5: 0.8, 6: 0.8})
    zero = score(config, {4: 0.0, 5: 0.8, 6: 0.8, 7: 0.0})
    assert missing.support_fit == pytest.approx(0.8) and missing.support_bins == 2
    assert missing.missing_fraction == pytest.approx(3 / 5)  # peak at bin 5: window is bins 3..7
    assert zero.support_fit == pytest.approx(0.4)
    nothing = score(config, {})
    assert (nothing.peak_fit, nothing.support_fit, nothing.preliminary_score) == (None,) * 3
    assert nothing.exclusions == (Exclusion.NO_USABLE_COMPATIBILITY,)
    all_zero = score(config, {i: 0.0 for i in range(13)})
    assert all_zero.preliminary_score == 0 and all_zero.peak_time is None
    assert Exclusion.R0_BELOW_MINIMUM in all_zero.exclusions


def test_isolated_evidence_is_flagged_and_cannot_be_shortlisted(config):
    result = score(config, {6: 1.0})
    assert result.isolated and result.support_fit == 1.0 and result.preliminary_score == 1.0
    assert result.exclusions == (Exclusion.TOO_FEW_SUPPORT_BINS,)


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"available": [i in (5, 6) for i in range(13)]},
         Exclusion.LOCAL_COVERAGE_BELOW_MINIMUM),
        ({"survival": [0.79 if i == 5 else 1.0 for i in range(13)]},
         Exclusion.SUPPORT_SURVIVAL_DEGRADED),
    ],
)
def test_coverage_and_survival_gates(config, kwargs, expected):
    assert score(config, {5: 0.9, 6: 0.9}, **kwargs).exclusions == (expected,)


def test_gate_boundaries(config):
    # Local coverage over 7 bins: 4 available is above one half. Survival exactly 0.8 passes.
    available = [i in (3, 4, 5, 6) for i in range(13)]
    assert not score(config, {5: 0.9, 6: 0.9}, available=available,
                     survival=[0.8] * 13).exclusions
    assert not score(config, {5: 0.2, 6: 0.2}).exclusions  # R0 exactly 0.2
    assert score(config, {5: 0.19, 6: 0.19}).exclusions == (Exclusion.R0_BELOW_MINIMUM,)
    # A degraded bin outside the support window does not disqualify.
    assert not score(config, {5: 0.9, 6: 0.9},
                     survival=[0.6 if i == 0 else 1.0 for i in range(13)]).exclusions


def scores(config, *values, **named) -> list[Score]:
    listed = {f"v{i}": v for i, v in enumerate(values)} | named
    return [score(config, {5: value, 6: value}, vessel=name) for name, value in listed.items()]


def test_top_three_then_expansion_to_five(config):
    chosen, cutoff, untested, ranked = shortlist(scores(config, 0.9, 0.8, 0.7, 0.4), config)
    assert (chosen, cutoff, untested) == (["v0", "v1", "v2"], pytest.approx(0.7), [])
    assert ranked == ["v0", "v1", "v2", "v3"]
    chosen, cutoff, untested, _ = shortlist(
        scores(config, 0.9, 0.8, 0.7, 0.65, 0.6, 0.62, 0.59), config)
    assert chosen == ["v0", "v1", "v2", "v3", "v5"]  # ordered by R0
    assert untested == ["v4"]  # within 0.1 of the cutoff but beyond the budget
    assert shortlist(scores(config, 0.5, 0.3), config)[:2] == (["v0", "v1"], None)


def test_ordering_is_deterministic_and_excluded_vessels_are_not_ranked(config):
    records = scores(config, b=0.5, a=0.5, c=0.05)
    chosen, _, _, ranked = shortlist(records[::-1], config)
    assert chosen == ranked == ["a", "b"]


def test_full_ranking_keeps_every_vessel_and_its_reasons(config):
    records = [report(m, vessel="near") for m in range(0, 121, 10)]
    records += [report(m, x=15_000, vessel="far") for m in range(0, 121, 10)]
    records += [report(60, vessel="single")]
    vessels = correlate(TIMES, origin(), records, config)
    ranking = preliminary_ranking(vessels, TIMES, origin(), config)
    assert ranking.status == PreliminaryStatus.AWAITING_FORWARD_TEST
    assert ranking.shortlist == ("near",) and ranking.scores[0].vessel_id == "near"
    assert {s.vessel_id for s in ranking.scores} == {"near", "far", "single"}
    assert ranking.selection == {"near": Selection.SHORTLISTED, "far": Selection.EXCLUDED,
                                 "single": Selection.EXCLUDED}
    assert (ranking.usable_bins, ranking.total_bins) == (13, 13)
    assert [v.name for v in ranking.variants] == ["tolerance_500_m", "tolerance_2000_m",
                                                  "peak_only"]
    assert preliminary_ranking(vessels[::-1], TIMES, origin(), config) == ranking


def test_anomalies_never_raise_a_score(config):
    steady = [report(m, vessel="a") for m in range(0, 121, 10)]
    gappy = [report(m, vessel="b") for m in (0, 10, 20, 100, 110, 120)]
    vessels = correlate(TIMES, origin(), steady + gappy, config)
    assert vessels[1].anomalies
    ranking = preliminary_ranking(vessels, TIMES, origin(), config)
    by_id = {s.vessel_id: s for s in ranking.scores}
    assert by_id["b"].preliminary_score <= by_id["a"].preliminary_score


def test_a_wider_tolerance_reveals_a_plausible_untested_vessel(config):
    # 2.2 km east of the mass cell centre: invisible at 0.5 and 1 km, compatible at 2 km.
    records = [report(m, x=500, vessel="near") for m in range(0, 121, 10)]
    records += [report(m, x=2700, vessel="edge") for m in range(0, 121, 10)]
    vessels = correlate(TIMES, origin(), records, config)
    ranking = preliminary_ranking(vessels, TIMES, origin(), config)
    assert ranking.shortlist == ("near",) and ranking.plausible_untested == ("edge",)
    assert ranking.selection["edge"] == Selection.PLAUSIBLE_UNTESTED
    wide = next(v for v in ranking.variants if v.name == "tolerance_2000_m")
    assert "edge" in wide.shortlist


def test_peak_only_can_lead_differently_from_r0(config):
    # "sharp" is perfect once and zero otherwise; "steady" is slightly off centre the whole time.
    records = [report(m, x=1000, vessel="steady") for m in range(0, 121, 10)]
    records += [report(m, x=(500 if m == 60 else 9000), vessel="sharp") for m in range(0, 121, 10)]
    ranking = preliminary_ranking(
        correlate(TIMES, origin(), records, config), TIMES, origin(), config)
    by_id = {s.vessel_id: s for s in ranking.scores}
    assert by_id["sharp"].peak_fit == 1.0 > by_id["steady"].peak_fit > by_id["sharp"].preliminary_score
    assert ranking.scores[0].vessel_id == "steady"
    peak = next(v for v in ranking.variants if v.name == "peak_only")
    assert (peak.leader, peak.change) == ("sharp", VariantChange.RANK_FLIP)
    assert ranking.rank_flip


def test_one_stable_leader_is_not_a_flip(config):
    vessels = correlate(TIMES, origin(), [report(m) for m in range(0, 121, 10)], config)
    ranking = preliminary_ranking(vessels, TIMES, origin(), config)
    assert [v.leader for v in ranking.variants] == ["v"] * 3
    assert {v.change for v in ranking.variants} == {VariantChange.NONE}
    assert not ranking.rank_flip and not ranking.eligibility_instability


def test_leader_to_none_is_eligibility_instability_not_a_flip(config):
    # 1.0 km off the mass: eligible at 1 and 2 km tolerance, invisible at 500 m.
    vessels = correlate(TIMES, origin(), [report(m, x=1500) for m in range(0, 121, 10)], config)
    ranking = preliminary_ranking(vessels, TIMES, origin(), config)
    assert ranking.shortlist == ("v",)
    narrow = next(v for v in ranking.variants if v.name == "tolerance_500_m")
    assert (narrow.leader, narrow.change) == (None, VariantChange.ELIGIBILITY_INSTABILITY)
    assert ranking.eligibility_instability and not ranking.rank_flip
    assert narrow.scores[0].preliminary_score == 0  # the variant's own result is preserved


def test_none_to_leader_is_eligibility_instability(config):
    # Eligible only at the 2 km tolerance.
    vessels = correlate(TIMES, origin(), [report(m, x=2700) for m in range(0, 121, 10)], config)
    ranking = preliminary_ranking(vessels, TIMES, origin(), config)
    assert ranking.shortlist == () and ranking.plausible_untested == ("v",)
    assert ranking.eligibility_instability and not ranking.rank_flip


@pytest.mark.parametrize(("baseline", "variant", "change"), [
    ("a", "a", VariantChange.NONE), (None, None, VariantChange.NONE),
    ("a", "b", VariantChange.RANK_FLIP), ("a", None, VariantChange.ELIGIBILITY_INSTABILITY),
    (None, "b", VariantChange.ELIGIBILITY_INSTABILITY),
])
def test_variant_change_definitions(baseline, variant, change):
    assert variant_change(baseline, variant) == change


def test_temporal_coverage_gate_and_no_candidate_status(config):
    quality = [Quality.INVALID] * 7 + [Quality.NORMAL] * 6
    density = origin(quality=quality)
    records = [report(m) for m in range(0, 121, 10)]
    ranking = preliminary_ranking(
        correlate(TIMES, density, records, config), TIMES, density, config)
    assert ranking.status == PreliminaryStatus.INSUFFICIENT_TEMPORAL_COVERAGE
    assert (ranking.usable_bins, ranking.total_bins) == (6, 13)
    half = origin(quality=[Quality.INVALID] * 6 + [Quality.NORMAL] * 7)  # 7 of 13 is enough
    assert preliminary_ranking(correlate(TIMES, half, records, config), TIMES, half,
                               config).status == PreliminaryStatus.AWAITING_FORWARD_TEST
    empty = preliminary_ranking((), TIMES, origin(), config)
    assert empty.status == PreliminaryStatus.NO_ELIGIBLE_CANDIDATE


def test_global_coverage_alone_excludes_nothing(config):
    vessels = correlate(TIMES, origin(), [report(m) for m in (40, 50, 60, 70)], config)
    assert vessels[0].coverage.global_coverage < 0.35
    ranking = preliminary_ranking(vessels, TIMES, origin(), config)
    assert ranking.shortlist == ("v",)
    assert ranking.scores[0].peak_time < WHEN - timedelta(minutes=40)


@pytest.mark.parametrize("names", [("a", "b"), ("b", "a")])
def test_a_tied_variant_lead_is_reported_whatever_the_names(config, names):
    # Both peak at 1.0, so the peak-only variant has two leaders; the baseline has one.
    steady, sharp = names
    records = [report(m, x=500, vessel=steady) for m in range(0, 121, 10)]
    records += [report(m, x=(500 if m == 60 else 9000), vessel=sharp) for m in range(0, 121, 10)]
    ranking = preliminary_ranking(
        correlate(TIMES, origin(), records, config), TIMES, origin(), config)
    by_id = {s.vessel_id: s for s in ranking.scores}
    assert by_id[steady].peak_fit == by_id[sharp].peak_fit == 1.0
    assert ranking.scores[0].vessel_id == steady
    peak = next(v for v in ranking.variants if v.name == "peak_only")
    assert peak.change == VariantChange.RANK_FLIP and ranking.rank_flip
