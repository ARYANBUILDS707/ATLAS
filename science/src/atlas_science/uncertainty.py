"""Member-level uncertainty (V3 p7, C07) with one random stream per member and purpose.

windage ~ uniform; current bias per component ~ normal(0, sigma) truncated at +/- bound;
diffusivity ~ uniform. A member's values and noise depend only on (seed, member), so adding members
or losing particles changes nothing else.
"""

import numpy as np
from scipy.stats import truncnorm

from atlas_science.config import ScientificConfig
from atlas_science.interfaces import MemberEnsemble

_PARAMETERS, _NOISE, _SEEDING = 0, 1, 2


def _generator(seed: int, purpose: int, member: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(purpose, member)))


def noise_generator(seed: int, member: int) -> np.random.Generator:
    """Source of a member's stochastic displacements."""
    return _generator(seed, _NOISE, member)


def seeding_generator(seed: int, member: int) -> np.random.Generator:
    """Source of a member's initial particle positions."""
    return _generator(seed, _SEEDING, member)


def sample_members(config: ScientificConfig, seed: int, count: int) -> MemberEnsemble:
    transport = config.transport
    draws = np.array([_generator(seed, _PARAMETERS, m).random(4) for m in range(count)]).T
    windage = transport.windage_min + draws[0] * (transport.windage_max - transport.windage_min)
    sigma, bound = transport.current_bias_sigma_ms, transport.current_bias_bound_ms
    if sigma > 0 and bound > 0:
        bias = truncnorm.ppf(draws[1:3], -bound / sigma, bound / sigma, scale=sigma)
    else:
        bias = np.zeros((2, count))
    low, high = transport.diffusivity_min_m2_s, transport.diffusivity_max_m2_s
    return MemberEnsemble(windage, bias[0], bias[1], low + draws[3] * (high - low))
