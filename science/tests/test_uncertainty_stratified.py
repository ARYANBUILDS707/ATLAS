"""Experimental stratified member sampling (D121): off by default, stratified when asked."""

import numpy as np

from atlas_science.methodology import approved_config
from atlas_science.uncertainty import member_sampling, sample_members


def test_default_sampling_is_unchanged_outside_the_experimental_block():
    config = approved_config()
    before = sample_members(config, 7, 10)
    with member_sampling("stratified"):
        inside = sample_members(config, 7, 10)
    after = sample_members(config, 7, 10)
    assert np.array_equal(before.windage, after.windage)
    assert not np.array_equal(before.windage, inside.windage)


def test_stratified_sampling_puts_one_member_in_each_windage_stratum():
    config = approved_config()
    t = config.transport
    with member_sampling("stratified"):
        members = sample_members(config, 3, 40)
    u = (members.windage - t.windage_min) / (t.windage_max - t.windage_min)
    assert sorted(np.floor(u * 40).astype(int)) == list(range(40))
    k = (members.diffusivity_m2_s - t.diffusivity_min_m2_s) / (
        t.diffusivity_max_m2_s - t.diffusivity_min_m2_s)
    assert sorted(np.floor(k * 40).astype(int)) == list(range(40))
