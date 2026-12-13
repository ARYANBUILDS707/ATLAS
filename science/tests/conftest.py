import copy

import pytest

# Values from V3 and the approved clarifications, stated here as test input, not as defaults.
CONFIG = {
    "schema_version": "1.0",
    "transport": {
        "horizon_hours": 12, "integration_step_s": 600, "members": 10,
        "particles_per_member": 100, "windage_min": 0.01, "windage_max": 0.04,
        "current_bias_sigma_ms": 0.10, "current_bias_bound_ms": 0.30,
        "diffusivity_min_m2_s": 1, "diffusivity_max_m2_s": 10,
        "diffusivity_distribution": "uniform",
        "interpolation_margin_m": None, "stochastic_spread_margin_m": None,
    },
    "density": {"grid_cell_m": 1000, "smoothing_m": None, "mass_region_levels": [0.5, 0.9]},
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
        "ambiguity_margin": 0.1, "rank_flip_variants": None,
    },
    "forward": {
        "initial_candidates": 3, "max_candidates": 5, "release_bins_per_candidate": 2,
        "release_bin_separation_minutes": 30, "moving_release_minutes": 30,
        "particles_per_hypothesis": 200,
    },
}


@pytest.fixture
def config_data() -> dict:
    return copy.deepcopy(CONFIG)
