import json
from pathlib import Path

from atlas_science.config import ScientificConfig
from atlas_science.methodology import approved_config

EXAMPLE = Path(__file__).resolve().parents[2] / "docs/examples/scientific-config.json"


def test_the_approved_configuration_is_the_documented_one():
    documented = ScientificConfig.model_validate(json.loads(EXAMPLE.read_text()))
    assert approved_config().sha256() == documented.sha256()


def test_only_the_horizon_varies():
    longer = approved_config(24).model_dump(mode="json")
    longer["transport"]["horizon_hours"] = 12
    assert ScientificConfig.model_validate(longer).sha256() == approved_config().sha256()
