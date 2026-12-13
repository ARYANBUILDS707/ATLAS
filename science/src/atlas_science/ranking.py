"""Preliminary compatibility, eligibility, shortlist and sensitivity (V3 p10-12).

    L  = max f(t)                      (earliest peak on a tie)
    S  = mean available f within +/-20 min of the peak, peak included; S = L if fewer than two
    R0 = peak_weight * L + support_weight * S

Scores are compatibility indices, not probabilities. Nothing here uses forward evidence, so this is
a preliminary ranking and never a decision. Anomalies are carried as context and enter no score.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from enum import StrEnum

import numpy as np
from pydantic import BaseModel, ConfigDict

from atlas_science.config import ScientificConfig
from atlas_science.density import OriginDensity, Quality
from atlas_science.matching import (
    LOCAL_WINDOW_S,
    FitState,
    PositionStatus,
    VesselEvidence,
    disk_compatibility,
)

_EPS = 1e-12
PEAK_ONLY = "peak_only"


class Exclusion(StrEnum):
    NO_USABLE_COMPATIBILITY = "NO_USABLE_COMPATIBILITY"
    R0_BELOW_MINIMUM = "R0_BELOW_MINIMUM"
    LOCAL_COVERAGE_BELOW_MINIMUM = "LOCAL_COVERAGE_BELOW_MINIMUM"
    TOO_FEW_SUPPORT_BINS = "TOO_FEW_SUPPORT_BINS"
    SUPPORT_SURVIVAL_DEGRADED = "SUPPORT_SURVIVAL_DEGRADED"


class Selection(StrEnum):
    SHORTLISTED = "SHORTLISTED"  # to be forward tested
    PLAUSIBLE_UNTESTED = "PLAUSIBLE_UNTESTED"
    ELIGIBLE_NOT_SHORTLISTED = "ELIGIBLE_NOT_SHORTLISTED"
    EXCLUDED = "EXCLUDED"


class PreliminaryStatus(StrEnum):
    AWAITING_FORWARD_TEST = "AWAITING_FORWARD_TEST"
    NO_ELIGIBLE_CANDIDATE = "NO_ELIGIBLE_CANDIDATE"
    INSUFFICIENT_TEMPORAL_COVERAGE = "INSUFFICIENT_TEMPORAL_COVERAGE"


class VariantChange(StrEnum):
    """How a sensitivity variant's leader compares with the baseline leader (C16)."""

    NONE = "NONE"
    RANK_FLIP = "RANK_FLIP"  # two different eligible vessels lead
    ELIGIBILITY_INSTABILITY = "ELIGIBILITY_INSTABILITY"  # a leader on one side only


def co_leaders(scores: Mapping[str, float]) -> frozenset[str]:
    """Every vessel with the top score: a tie has several leaders, not the first by ID (C18)."""
    top = max(scores.values(), default=0.0)
    return frozenset(v for v, s in scores.items() if top - s <= _EPS)


def variant_change(
    baseline: str | frozenset[str] | None, variant: str | frozenset[str] | None
) -> VariantChange:
    """Compare leaders, or sets of tied leaders; an empty set or None means no leader."""
    if baseline == variant:
        return VariantChange.NONE
    if not baseline or not variant:
        return VariantChange.ELIGIBILITY_INSTABILITY
    return VariantChange.RANK_FLIP


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Score(_Frozen):
    vessel_id: str
    peak_fit: float | None
    support_fit: float | None
    preliminary_score: float | None
    peak_time: datetime | None  # None when no compatibility is above zero
    support_bins: int
    window_bins: int
    missing_fraction: float | None
    isolated: bool
    min_support_survival: float | None
    local_coverage: float | None
    exclusions: tuple[Exclusion, ...]
    support_evidence: tuple[str, ...]  # AIS report IDs behind the support bins


class Variant(_Frozen):
    name: str
    scores: tuple[Score, ...]  # by vessel ID
    shortlist: tuple[str, ...]
    leader: str | None
    change: VariantChange


class PreliminaryRanking(_Frozen):
    status: PreliminaryStatus
    scores: tuple[Score, ...]  # baseline: eligible by (-R0, ID), then excluded by ID
    selection: dict[str, Selection]
    shortlist: tuple[str, ...]
    cutoff: float | None  # R0 of the last initial candidate
    plausible_untested: tuple[str, ...]
    variants: tuple[Variant, ...]
    rank_flip: bool
    eligibility_instability: bool
    usable_bins: int
    total_bins: int
    degraded_bins: int


def score_series(
    vessel_id: str,
    times: Sequence[datetime],
    fits: Sequence[float | None],
    available: Sequence[bool],
    eligible: Sequence[bool],
    survival: Sequence[float],
    evidence: Sequence[tuple[str, ...]],
    config: ScientificConfig,
) -> Score:
    """Scores and gate failures of one vessel. All sequences follow `times`, ascending."""
    seconds = np.array([t.timestamp() for t in times])
    values = np.array([np.nan if f is None else f for f in fits], float)
    gates, scoring = config.gates, config.scoring
    known = np.isfinite(values)
    base = dict(vessel_id=vessel_id, peak_time=None, support_bins=0, window_bins=0,
                missing_fraction=None, isolated=False, min_support_survival=None,
                local_coverage=None, support_evidence=())
    if not known.any():
        return Score(peak_fit=None, support_fit=None, preliminary_score=None,
                     exclusions=(Exclusion.NO_USABLE_COMPATIBILITY,), **base)

    peak = float(np.nanmax(values))
    support = peak
    if peak > 0:
        index = int(np.flatnonzero(known & (values >= peak - _EPS))[0])  # earliest on a tie
        distance = np.abs(seconds - seconds[index])
        window = distance <= scoring.support_window_minutes * 60 + 1e-6
        used = window & known
        isolated = int(used.sum()) < gates.min_support_bins
        if not isolated:
            support = float(values[used].mean())
        near = (distance <= LOCAL_WINDOW_S + 1e-6) & np.asarray(eligible)
        base.update(
            peak_time=times[index],
            support_bins=int(used.sum()),
            window_bins=int(window.sum()),
            missing_fraction=float(1 - used.sum() / window.sum()),
            isolated=isolated,
            min_support_survival=float(np.min(np.asarray(survival)[used])),
            local_coverage=float((near & np.asarray(available)).sum() / near.sum()),
            support_evidence=tuple(dict.fromkeys(
                i for k in np.flatnonzero(used) for i in evidence[k])),
        )
    preliminary = scoring.peak_weight * peak + scoring.support_weight * support

    failed = []
    if preliminary < gates.min_preliminary_score - _EPS:
        failed.append(Exclusion.R0_BELOW_MINIMUM)
    if base["local_coverage"] is None or base["local_coverage"] < gates.min_local_coverage - _EPS:
        failed.append(Exclusion.LOCAL_COVERAGE_BELOW_MINIMUM)
    if base["support_bins"] < gates.min_support_bins:
        failed.append(Exclusion.TOO_FEW_SUPPORT_BINS)
    if base["min_support_survival"] is not None and (
        base["min_support_survival"] < gates.survival_degraded_below - _EPS
    ):
        failed.append(Exclusion.SUPPORT_SURVIVAL_DEGRADED)
    return Score(peak_fit=peak, support_fit=support, preliminary_score=preliminary,
                 exclusions=tuple(failed), **base)


def shortlist(
    scores: Sequence[Score], config: ScientificConfig, key: str = "preliminary_score"
) -> tuple[list[str], float | None, list[str], list[str]]:
    """(shortlist, cutoff, plausible untested, all eligible IDs in rank order) by `key`."""
    forward = config.forward
    eligible = sorted(
        (s for s in scores if not s.exclusions), key=lambda s: (-getattr(s, key), s.vessel_id)
    )
    chosen = [s.vessel_id for s in eligible[: forward.initial_candidates]]
    cutoff = None
    untested: list[str] = []
    if len(eligible) >= forward.initial_candidates:
        cutoff = getattr(eligible[forward.initial_candidates - 1], key)
        for item in eligible[forward.initial_candidates :]:
            if getattr(item, key) >= cutoff - config.gates.ambiguity_margin - _EPS:
                (chosen if len(chosen) < forward.max_candidates else untested).append(
                    item.vessel_id)
    return chosen, cutoff, untested, [s.vessel_id for s in eligible]


def _variant_fits(vessels, times, density, radius_m) -> dict[str, list[float | None]]:
    """Compatibility at another tolerance radius, from the stored positions."""
    order = {t: i for i, t in enumerate(times)}
    transformer = density.grid.transformer()
    fits: dict[str, list[float | None]] = {
        v.vessel_id: [None] * len(v.samples) for v in vessels
    }
    by_time: dict[datetime, list] = {}
    for vessel in vessels:
        for k, sample in enumerate(vessel.samples):
            if sample.fit_state == FitState.VALUE:
                by_time.setdefault(sample.time, []).append((vessel.vessel_id, k, sample))
    for time, items in by_time.items():
        x, y = transformer.transform([s.lon for *_, s in items], [s.lat for *_, s in items])
        values = disk_compatibility(
            density.grid, density.density[order[time]], np.asarray(x), np.asarray(y), radius_m
        )
        for (vessel_id, k, _), value in zip(items, values, strict=True):
            fits[vessel_id][k] = float(value)
    return fits


def preliminary_ranking(
    vessels: Sequence[VesselEvidence],
    times: Sequence[datetime],
    density: OriginDensity,
    config: ScientificConfig,
) -> PreliminaryRanking:
    """`times` and `density` are the origin slices; vessel evidence comes from `correlate`."""
    order = {t: i for i, t in enumerate(times)}
    vessels = sorted(vessels, key=lambda v: v.vessel_id)

    def scored(fits: dict[str, list[float | None]] | None) -> list[Score]:
        result = []
        for vessel in vessels:
            samples = vessel.samples
            index = [order[s.time] for s in samples]
            result.append(score_series(
                vessel.vessel_id,
                [s.time for s in samples],
                [s.fit for s in samples] if fits is None else fits[vessel.vessel_id],
                [s.status != PositionStatus.UNAVAILABLE for s in samples],
                [density.quality[i] != Quality.INVALID for i in index],
                [float(density.grid_fraction[i]) for i in index],
                [s.evidence for s in samples],
                config,
            ))
        return result

    baseline = scored(None)
    chosen, cutoff, untested, ranked = shortlist(baseline, config)
    def leading(scores: Sequence[Score], key: str) -> frozenset[str]:
        return co_leaders({s.vessel_id: getattr(s, key) for s in scores if not s.exclusions})

    leaders = leading(baseline, "preliminary_score")

    variants = []
    for radius in config.sensitivity.tolerance_radii_m:
        if radius == config.matching.tolerance_radius_m:
            continue
        scores = scored(_variant_fits(vessels, times, density, radius))
        picked, _, _, ids = shortlist(scores, config)
        first = ids[0] if ids else None
        variants.append(Variant(name=f"tolerance_{radius:g}_m", scores=tuple(scores),
                                shortlist=tuple(picked), leader=first,
                                change=variant_change(
                                    leaders, leading(scores, "preliminary_score"))))
    if config.sensitivity.peak_only:
        picked, _, _, ids = shortlist(baseline, config, key="peak_fit")
        first = ids[0] if ids else None
        variants.append(Variant(name=PEAK_ONLY, scores=tuple(baseline),
                                shortlist=tuple(picked), leader=first,
                                change=variant_change(leaders, leading(baseline, "peak_fit"))))

    elsewhere = sorted({v for variant in variants for v in variant.shortlist} - set(chosen))
    untested = untested + [v for v in elsewhere if v not in untested]

    usable = int((density.quality != Quality.INVALID).sum())
    total = len(density.quality)
    if usable < config.gates.min_usable_origin_fraction * total - _EPS:
        status = PreliminaryStatus.INSUFFICIENT_TEMPORAL_COVERAGE
    elif not chosen and not untested:
        status = PreliminaryStatus.NO_ELIGIBLE_CANDIDATE
    else:
        status = PreliminaryStatus.AWAITING_FORWARD_TEST

    by_id = {s.vessel_id: s for s in baseline}
    selection = {
        v: Selection.SHORTLISTED if v in chosen
        else Selection.PLAUSIBLE_UNTESTED if v in untested
        else Selection.EXCLUDED if by_id[v].exclusions
        else Selection.ELIGIBLE_NOT_SHORTLISTED
        for v in by_id
    }
    ordered = [by_id[v] for v in ranked] + [s for s in baseline if s.vessel_id not in ranked]
    return PreliminaryRanking(
        status=status,
        scores=tuple(ordered),
        selection=selection,
        shortlist=tuple(chosen),
        cutoff=cutoff,
        plausible_untested=tuple(untested),
        variants=tuple(variants),
        rank_flip=any(v.change == VariantChange.RANK_FLIP for v in variants),
        eligibility_instability=any(
            v.change == VariantChange.ELIGIBILITY_INSTABILITY for v in variants),
        usable_bins=usable,
        total_bins=total,
        degraded_bins=int((density.quality == Quality.DEGRADED).sum()),
    )
