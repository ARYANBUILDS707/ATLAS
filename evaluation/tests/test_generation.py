"""The generator itself: reproducibility and the analytical cases."""

import json

import numpy as np
import pytest

from atlas_evaluation.families import build
from atlas_evaluation.generate import Layout, check, generate
from atlas_evaluation.geo import distance_m, offset

LAYOUT = Layout()


def test_same_seed_is_byte_identical_and_other_seed_differs():
    entry = {"family": "F02", "seed": 1201}
    first, again = build("dev", entry), build("dev", entry)
    assert first.files == again.files and first.truth == again.truth
    other = build("dev", {"family": "F02", "seed": 1299})
    assert all(first.files[name] != other.files[name] for name in first.files)


@pytest.mark.parametrize("split", ["dev", "heldout"])
def test_committed_fixtures_regenerate_exactly(split):
    assert check(LAYOUT, split) == []


def test_held_out_cannot_be_overwritten_by_accident():
    with pytest.raises(SystemExit, match="frozen"):
        generate(LAYOUT, "heldout")


def test_analytical_drift_and_stationary_cases():
    for variant, seed in (("a", 1101), ("b", 1102)):
        truth = build("dev", {"family": "F01", "variant": variant, "seed": seed}).truth
        u, v = truth["analytic"]["current_ms"]
        release = truth["release"]
        end = truth["reference_trajectory"][-1][0]
        age = (np.datetime64(end[:-1]) - np.datetime64(release["start"][:-1])).astype(float)
        expected = offset(release["lon"], release["lat"], u * age, v * age)
        # 10 m covers the finite particle disk and the flat-earth approximation used here.
        assert distance_m(*truth["analytic"]["particle_mean_end"], *expected) < 10
        assert truth["transport"]["fluctuation"] is None
        assert (u, v) == (0.0, 0.0) if variant == "b" else np.hypot(u, v) > 0.19


def test_truth_records_no_seed_in_public_files():
    case = build("dev", {"family": "F02", "seed": 1201})
    assert "seed" in case.truth
    assert b"seed" not in b"".join(case.files.values())
    assert json.loads(case.files["case.json"])["review_status"] == "pending"
