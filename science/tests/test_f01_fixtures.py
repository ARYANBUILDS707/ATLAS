"""F01 (V3 p15): constant and zero drift on the two development fixtures.

Evaluator-side test: reads development ground truth only. Held-out data is never opened.
"""

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from pyproj import Geod
from shapely.geometry import shape

from atlas_science.config import ScientificConfig
from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.interfaces import MemberEnsemble, Particles
from atlas_science.preflight import clear
from atlas_science.transport import simulate

REPO = Path(__file__).resolve().parents[2]
TRUTH = sorted((REPO / "evaluation" / "truth" / "dev").glob("*/truth.json"))
F01 = [p for p in TRUTH if json.loads(p.read_text())["family"] == "F01"]
GEOD = Geod(ellps="WGS84")


@pytest.mark.skipif(not F01, reason="repository fixtures not present")
@pytest.mark.parametrize("path", F01, ids=lambda p: json.loads(p.read_text())["variant"])
def test_drift_matches_the_analytical_truth(config_data, path):
    truth = json.loads(path.read_text())
    folder = REPO / "data" / "fixtures" / "dev" / path.parent.name
    feature = json.loads((folder / "slick.geojson").read_text())
    observed = datetime.fromisoformat(feature["properties"]["observed_at"])
    field = NetcdfForcingProvider((folder / "forcing.nc").read_bytes()).field
    clearance = clear(field, shape(feature["geometry"]), observed,
                      ScientificConfig.model_validate(config_data))
    released = datetime.fromisoformat(truth["release"]["start"])
    still = MemberEnsemble(*(np.zeros(1) for _ in range(4)))

    def transport(point, start, end):
        one = Particles(np.array([point[0]]), np.array([point[1]]), np.zeros(1, int), np.ones(1))
        result = simulate(clearance, one, still, start, end, seed=0)
        assert result.alive.all()
        return result.last_lon[0], result.last_lat[0]

    source = truth["release"]["lon"], truth["release"]["lat"]
    end = truth["analytic"]["particle_mean_end"]
    forward = transport(source, released, observed)
    backward = transport(end, observed, released)
    if truth["variant"] == "b":
        assert forward == source  # zero drift, zero diffusion: exactly stationary
    # The truth mean carries a few metres of sampling scatter from its 200 m release disk.
    assert GEOD.inv(*forward, *end)[2] <= 10
    assert GEOD.inv(*backward, *source)[2] <= 10


@pytest.mark.skipif(not F01, reason="repository fixtures not present")
def test_both_f01_variants_exist():
    assert sorted(json.loads(p.read_text())["variant"] for p in F01) == ["a", "b"]
