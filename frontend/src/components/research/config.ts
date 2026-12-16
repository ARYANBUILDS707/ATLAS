// The scientific configuration recorded with a run (or the approved one before any run). Field names
// follow atlas_science.config; anything absent is shown as unavailable, never assumed.

export interface ScienceConfig {
  schema_version?: string;
  transport?: {
    horizon_hours?: number;
    integration_step_s?: number;
    members?: number;
    particles_per_member?: number;
    windage_min?: number;
    windage_max?: number;
    current_bias_sigma_ms?: number;
    current_bias_bound_ms?: number;
    diffusivity_min_m2_s?: number;
    diffusivity_max_m2_s?: number;
    diffusivity_distribution?: string;
  };
  density?: { grid_cell_m?: number; smoothing_m?: number; mass_region_levels?: number[] };
  matching?: { interval_s?: number; tolerance_radius_m?: number; max_gap_minutes?: number; max_speed_knots?: number };
  scoring?: {
    peak_weight?: number;
    support_weight?: number;
    support_window_minutes?: number;
    preliminary_weight?: number;
    forward_weight?: number;
  };
  gates?: {
    survival_degraded_below?: number;
    survival_invalid_below?: number;
    min_local_coverage?: number;
    min_preliminary_score?: number;
    min_forward_score?: number;
    ambiguity_margin?: number;
  };
  forward?: {
    release_bins_per_candidate?: number;
    release_bin_separation_minutes?: number;
    moving_release_minutes?: number;
    particles_per_hypothesis?: number;
  };
}

/** The equations below are those of the V3 methodology only (atlas-v3/...). */
export const isV3 = (methodologyId: string | null | undefined) => !!methodologyId?.startsWith("atlas-v3/");

export const num = (value: number | undefined | null, digits = 2) =>
  value === undefined || value === null ? "unavailable" : Number(value.toFixed(digits)).toString();
