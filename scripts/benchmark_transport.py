"""Time a 12 h backward transport on a development fixture.

    cd science && uv run python ../scripts/benchmark_transport.py

Uses investigation inputs only. Particles are placed uniformly in the slick's bounding box; this is
a timing workload, not the M2.2 seeding method.
"""

import json
import platform
import statistics
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from shapely.geometry import shape

from atlas_science.config import ScientificConfig
from atlas_science.forcing import NetcdfForcingProvider, max_speed
from atlas_science.interfaces import Particles
from atlas_science.preflight import PreflightFailed, clear
from atlas_science.transport import simulate
from atlas_science.uncertainty import sample_members

REPO = Path(__file__).resolve().parents[1]
MEMBERS = 10


def main() -> None:
    config = json.loads((REPO / "docs" / "examples" / "scientific-config.json").read_text())
    for folder in sorted((REPO / "data" / "fixtures" / "dev").iterdir()):
        feature = json.loads((folder / "slick.geojson").read_text())
        slick = shape(feature["geometry"])
        observed = datetime.fromisoformat(feature["properties"]["observed_at"])
        field = NetcdfForcingProvider((folder / "forcing.nc").read_bytes()).field
        if max_speed(field, "wind") == 0:
            continue  # the analytical cases are not a representative workload
        try:
            clear(field, slick, observed, ScientificConfig.model_validate(config))
            break  # the first variable-forcing fixture that passes preflight
        except PreflightFailed:
            continue

    print(f"{platform.machine()}, fixture {folder.name}, {MEMBERS} members, 12 h backward")
    rng = np.random.default_rng(0)
    min_lon, min_lat, max_lon, max_lat = slick.bounds
    for step in (600, 300):
        config["transport"]["integration_step_s"] = step
        clearance = clear(field, slick, observed, ScientificConfig.model_validate(config))
        ensemble = sample_members(clearance.config, seed=1, count=MEMBERS)
        for count in (500, 1000, 2000):
            swarm = Particles(
                rng.uniform(min_lon, max_lon, count), rng.uniform(min_lat, max_lat, count),
                np.arange(count) % MEMBERS, np.full(count, 1 / count),
            )
            timings = []
            for _ in range(5):
                started = time.perf_counter()
                result = simulate(clearance, swarm, ensemble, observed,
                                  observed - timedelta(hours=12), seed=1)
                timings.append(time.perf_counter() - started)
            print(f"dt={step:3d} s  particles={count:5d}  steps={len(result.times) - 1:3d}  "
                  f"median {statistics.median(timings):.3f} s  max {max(timings):.3f} s  "
                  f"survival {result.survival[-1]:.3f}")


if __name__ == "__main__":
    main()
