"""The approved configuration of the current methodology (`validation.METHODOLOGY_ID`).

These are the V3 values with the approved clarifications, stated once under an explicit name: they
are not field defaults. Only the horizon may vary (V3 p8: configurable up to 24 h). A run made
with any other value would be a different methodology and needs a new ID.
"""

import copy

from atlas_science.config import ScientificConfig

_APPROVED = {
    "schema_version": "1.2",
    "transport": {
        "horizon_hours": 12, "integration_step_s": 600, "members": 10,
        "particles_per_member": 100, "windage_min": 0.01, "windage_max": 0.04,
        "current_bias_sigma_ms": 0.10, "current_bias_bound_ms": 0.30,
        "diffusivity_min_m2_s": 1, "diffusivity_max_m2_s": 10,
        "diffusivity_distribution": "uniform",
        "interpolation_margin_cells": 1, "stochastic_margin_sigmas": 5,
    },
    "density": {"grid_cell_m": 1000, "smoothing_m": 0, "mass_region_levels": [0.5, 0.9]},
    "matching": {
        "interval_s": 600, "tolerance_radius_m": 1000, "max_gap_minutes": 30,
        "max_speed_knots": 40,
    },
    "scoring": {
        "peak_weight": 0.75, "support_weight": 0.25, "support_window_minutes": 20,
        "preliminary_weight": 0.6, "forward_weight": 0.4,
    },
    "gates": {
        "survival_degraded_below": 0.8, "survival_invalid_below": 0.5,
        "min_local_coverage": 0.5, "min_preliminary_score": 0.2, "min_forward_score": 0.1,
        "ambiguity_margin": 0.1, "min_usable_origin_fraction": 0.5, "min_support_bins": 2,
    },
    "forward": {
        "initial_candidates": 3, "max_candidates": 5, "release_bins_per_candidate": 2,
        "release_bin_separation_minutes": 30, "moving_release_minutes": 30,
        "particles_per_hypothesis": 200,
    },
    "sensitivity": {
        "final_weight_pairs": [[0.6, 0.4], [0.4, 0.6], [0.8, 0.2]],
        "tolerance_radii_m": [500, 1000, 2000], "peak_only": True,
    },
}


def approved_config(horizon_hours: float = 12) -> ScientificConfig:
    values = copy.deepcopy(_APPROVED)
    values["transport"]["horizon_hours"] = horizon_hours
    return ScientificConfig.model_validate(values)
