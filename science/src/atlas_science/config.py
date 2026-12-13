"""Versioned scientific configuration.

No field has a scientific default: callers state every value, and it is snapshotted with the run.
Fields typed `| None` belong to open questions (docs/DECISIONS.md) and stay unset until their module.
"""

import hashlib
import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.2"

Positive = Annotated[float, Field(gt=0)]
NonNegative = Annotated[float, Field(ge=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Count = Annotated[int, Field(gt=0)]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class TransportConfig(_Frozen):
    horizon_hours: Annotated[float, Field(gt=0, le=24)]
    integration_step_s: Positive
    members: Count
    particles_per_member: Count
    windage_min: Fraction
    windage_max: Fraction
    current_bias_sigma_ms: NonNegative
    current_bias_bound_ms: NonNegative
    diffusivity_min_m2_s: NonNegative
    diffusivity_max_m2_s: NonNegative
    diffusivity_distribution: Literal["uniform"]
    interpolation_margin_cells: NonNegative  # preflight buffer, in native grid cells
    stochastic_margin_sigmas: NonNegative  # preflight buffer: k in k * sqrt(2 K_max T)

    @model_validator(mode="after")
    def ordered_ranges(self) -> Self:
        if self.windage_min > self.windage_max:
            raise ValueError("windage_min exceeds windage_max")
        if self.diffusivity_min_m2_s > self.diffusivity_max_m2_s:
            raise ValueError("diffusivity_min_m2_s exceeds diffusivity_max_m2_s")
        return self


class DensityConfig(_Frozen):
    grid_cell_m: Positive
    smoothing_m: NonNegative | None  # Gaussian sigma; 0 is off. Backtracking rejects None.
    mass_region_levels: tuple[Annotated[float, Field(gt=0, lt=1)], ...] = Field(min_length=1)


class MatchingConfig(_Frozen):
    interval_s: Positive
    tolerance_radius_m: Positive
    max_gap_minutes: Positive
    max_speed_knots: Positive


class ScoringConfig(_Frozen):
    peak_weight: Fraction
    support_weight: Fraction
    support_window_minutes: Positive
    preliminary_weight: Fraction
    forward_weight: Fraction

    @model_validator(mode="after")
    def weights_sum_to_one(self) -> Self:
        for first, second in (
            (self.peak_weight, self.support_weight),
            (self.preliminary_weight, self.forward_weight),
        ):
            if abs(first + second - 1.0) > 1e-9:
                raise ValueError("score weight pairs must sum to 1")
        return self


class GateConfig(_Frozen):
    survival_degraded_below: Fraction
    survival_invalid_below: Fraction
    min_local_coverage: Fraction
    min_preliminary_score: Fraction
    min_forward_score: Fraction
    ambiguity_margin: Fraction
    min_usable_origin_fraction: Fraction  # Q10, provisional
    min_support_bins: Count  # Q5

    @model_validator(mode="after")
    def ordered_survival(self) -> Self:
        if self.survival_invalid_below > self.survival_degraded_below:
            raise ValueError("survival_invalid_below exceeds survival_degraded_below")
        return self


class ForwardConfig(_Frozen):
    initial_candidates: Count
    max_candidates: Count
    release_bins_per_candidate: Count
    release_bin_separation_minutes: Positive
    moving_release_minutes: Positive
    particles_per_hypothesis: Count

    @model_validator(mode="after")
    def ordered_candidates(self) -> Self:
        if self.initial_candidates > self.max_candidates:
            raise ValueError("initial_candidates exceeds max_candidates")
        return self


class SensitivityConfig(_Frozen):
    """Investigation-time variants (Q11)."""

    final_weight_pairs: tuple[tuple[Fraction, Fraction], ...] = Field(min_length=1)
    tolerance_radii_m: tuple[Positive, ...] = Field(min_length=1)
    peak_only: bool

    @model_validator(mode="after")
    def weights_sum_to_one(self) -> Self:
        if any(abs(a + b - 1.0) > 1e-9 for a, b in self.final_weight_pairs):
            raise ValueError("final weight pairs must sum to 1")
        return self


class ScientificConfig(_Frozen):
    schema_version: Literal["1.2"]
    transport: TransportConfig
    density: DensityConfig
    matching: MatchingConfig
    scoring: ScoringConfig
    gates: GateConfig
    forward: ForwardConfig
    sensitivity: SensitivityConfig

    def canonical_json(self) -> str:
        """Deterministic serialization: sorted keys, no whitespace, no NaN, -0.0 as 0.0."""
        return canonical_json(self.model_dump(mode="json"))

    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


def canonical_json(value: object) -> str:
    """Canonical form used for hashing. Raises ValueError on NaN or Infinity."""
    return json.dumps(
        _normalize(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _normalize(value: object) -> object:
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("canonical JSON requires string keys")
        return {key: _normalize(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_normalize(item) for item in value]
    if isinstance(value, float) and value == 0.0:
        return 0.0
    return value
