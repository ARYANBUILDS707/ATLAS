from pathlib import Path

import pytest
from pydantic import ValidationError

from atlas_science.config import ScientificConfig, canonical_json


def build(data) -> ScientificConfig:
    return ScientificConfig.model_validate(data)


def reorder(value):
    if isinstance(value, dict):
        return {key: reorder(value[key]) for key in reversed(list(value))}
    return value


def test_hash_is_independent_of_key_order_and_int_or_float_spelling(config_data):
    first = build(config_data)
    other = reorder(config_data)
    other["transport"]["horizon_hours"] = 12.0
    assert build(other).sha256() == first.sha256()
    assert len(first.sha256()) == 64


def test_hash_changes_with_any_value(config_data):
    first = build(config_data).sha256()
    config_data["gates"]["ambiguity_margin"] = 0.11
    assert build(config_data).sha256() != first


def test_round_trip_through_canonical_json(config_data):
    first = build(config_data)
    assert ScientificConfig.model_validate_json(first.canonical_json()) == first


def test_negative_zero_hashes_like_zero():
    assert canonical_json({"a": -0.0}) == canonical_json({"a": 0.0})


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_values_rejected(config_data, bad):
    config_data["transport"]["integration_step_s"] = bad
    with pytest.raises(ValidationError):
        build(config_data)
    with pytest.raises(ValueError):
        canonical_json({"a": [bad]})


@pytest.mark.parametrize(
    "path",
    [("schema_version",), ("transport", "horizon_hours"), ("density", "smoothing_m"),
     ("gates", "min_support_bins"), ("sensitivity", "peak_only")],
)
def test_nothing_is_defaulted(config_data, path):
    target = config_data
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    with pytest.raises(ValidationError):
        build(config_data)


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [("transport", "horizon_hours", 25), ("transport", "windage_min", 0.5),
     ("scoring", "support_weight", 0.5), ("gates", "survival_invalid_below", 0.9),
     ("forward", "initial_candidates", 6), ("transport", "unknown_field", 1)],
)
def test_invalid_values_rejected(config_data, section, field, value):
    config_data[section][field] = value
    with pytest.raises(ValidationError):
        build(config_data)


def test_snapshot_is_immutable(config_data):
    config = build(config_data)
    with pytest.raises(ValidationError):
        config.transport.members = 20


def test_documented_example_config_is_valid_and_matches_the_test_values(config_data):
    path = Path(__file__).resolve().parents[2] / "docs" / "examples" / "scientific-config.json"
    if not path.is_file():
        pytest.skip("repository documentation not present")
    assert ScientificConfig.model_validate_json(path.read_text()).sha256() == build(
        config_data).sha256()
