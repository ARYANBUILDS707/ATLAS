"""The x1 generator copy (D120) reproduces the frozen generator, and `dense` adds traffic."""

import tomllib

import pandas as pd
import io

from atlas_evaluation import families, families_x1
from atlas_evaluation.generate import REPO


def test_copy_matches_the_frozen_generator_for_every_registered_case():
    seeds = tomllib.loads((REPO / "evaluation" / "seeds.toml").read_text())
    for split in ("dev", "heldout"):
        for entry in seeds[split]:
            a, b = families.build(split, entry), families_x1.build(split, entry)
            assert a.files == b.files and a.truth == b.truth


def test_dense_variant_adds_unrelated_vessels():
    plain = families_x1.build("x1dev", {"family": "F02", "seed": 4242})
    dense = families_x1.build("x1dev", {"family": "F02", "variant": "dense", "seed": 4242})
    count = lambda case: pd.read_csv(io.BytesIO(case.files["ais.csv"])).vessel_id.nunique()  # noqa: E731
    assert count(dense) >= count(plain) + 12


def test_x1_seeds_are_disjoint_from_the_original_seeds():
    original = tomllib.loads((REPO / "evaluation" / "seeds.toml").read_text())
    x1 = tomllib.loads((REPO / "evaluation" / "seeds_x1.toml").read_text())
    used = {e["seed"] for split in original.values() for e in split}
    new = [e["seed"] for split in x1.values() for e in split]
    assert len(new) == len(set(new)) == 49 and not used & set(new)
