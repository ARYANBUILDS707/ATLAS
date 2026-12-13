import copy
from datetime import UTC, datetime

import numpy as np
import pytest
import xarray as xr

from atlas_science.forcing import NetcdfForcingProvider

# Values from V3 and the approved clarifications, stated here as test input, not as defaults.
CONFIG = {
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


@pytest.fixture
def config_data() -> dict:
    return copy.deepcopy(CONFIG)


WHEN = datetime(2026, 1, 1, 12, tzinfo=UTC)
NAMES = ("u_current", "v_current", "u_wind", "v_wind")


def forcing_dataset(
    lats=None, lons=None, hours=None, land=None, missing=None, values=None, **attrs
) -> xr.Dataset:
    """A small forcing file built in code. `values(name, seconds, lat, lon)` gives the field."""
    lats = np.round(np.arange(14.0, 16.01, 0.1), 4) if lats is None else np.asarray(lats, float)
    lons = np.round(np.arange(71.0, 73.01, 0.1), 4) if lons is None else np.asarray(lons, float)
    hours = np.arange(-14.0, 1.01, 1.0) if hours is None else np.asarray(hours, float)
    seconds = WHEN.timestamp() + hours * 3600
    default = {"u_current": 0.2, "v_current": 0.1, "u_wind": 5.0, "v_wind": -2.0}
    t, la, lo = np.meshgrid(seconds, lats, lons, indexing="ij")
    water = np.ones((lats.size, lons.size), "i1")
    if land is not None:
        water[land(*np.meshgrid(lats, lons, indexing="ij"))] = 0
    valid = np.ones(t.shape, "i1")
    if missing is not None:
        valid[missing(t - WHEN.timestamp(), la, lo)] = 0
    data = {}
    for name in NAMES:
        field = np.full(t.shape, default[name]) if values is None else values(name, t, la, lo)
        field = np.where((valid == 1) & (water[None] == 1), field, np.nan)
        data[name] = (("time", "lat", "lon"), field, {"units": "m/s"})
    data["water_mask"] = (("lat", "lon"), water)
    data["valid_mask"] = (("time", "lat", "lon"), valid)
    return xr.Dataset(
        data,
        coords={"time": ("time", seconds, {"units": "seconds since 1970-01-01 00:00:00"}),
                "lat": lats, "lon": lons},
        attrs={"time_zone": "UTC", "surface_depth_m": 0.0, "includes_tides": "true", **attrs},
    )


def netcdf(dataset: xr.Dataset) -> bytes:
    return bytes(dataset.to_netcdf(engine="scipy", format="NETCDF3_64BIT"))


def field_of(**kwargs):
    return NetcdfForcingProvider(netcdf(forcing_dataset(**kwargs))).field
