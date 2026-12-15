"""Member-level uncertainty (V3 p7, C07) with one random stream per member and purpose.

windage ~ uniform; current bias per component ~ normal(0, sigma) truncated at +/- bound;
diffusivity ~ uniform. A member's values and noise depend only on (seed, member), so adding members
or losing particles changes nothing else.
"""

import contextvars
from contextlib import contextmanager
from typing import Literal

import numpy as np
from scipy.stats import truncnorm

from atlas_science.config import ScientificConfig
from atlas_science.interfaces import MemberEnsemble

_PARAMETERS, _NOISE, _SEEDING, _STRATA = 0, 1, 2, 3
# Experimental (final sprint, D121): stratified member sampling, used only inside an explicit
# `member_sampling("stratified")` block by the x1 study. The approved methodology never sets it.
_SAMPLING: contextvars.ContextVar[str] = contextvars.ContextVar(
    "atlas_member_sampling", default="independent")


@contextmanager
def member_sampling(kind: Literal["independent", "stratified"]):
    token = _SAMPLING.set(kind)
    try:
        yield
    finally:
        _SAMPLING.reset(token)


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
    if _SAMPLING.get() == "stratified":
        # Latin hypercube: each parameter has exactly one member in each of `count` equal strata.
        strata = np.array([_generator(seed, _STRATA, d).permutation(count) for d in range(4)])
        draws = (strata + draws) / count
    windage = transport.windage_min + draws[0] * (transport.windage_max - transport.windage_min)
    sigma, bound = transport.current_bias_sigma_ms, transport.current_bias_bound_ms
    if sigma > 0 and bound > 0:
        bias = truncnorm.ppf(draws[1:3], -bound / sigma, bound / sigma, scale=sigma)
    else:
        bias = np.zeros((2, count))
    low, high = transport.diffusivity_min_m2_s, transport.diffusivity_max_m2_s
    return MemberEnsemble(windage, bias[0], bias[1], low + draws[3] * (high - low))
