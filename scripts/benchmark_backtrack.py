"""Time a full 12 h ensemble backtrack with artifacts on a development fixture.

    cd science && uv run python ../scripts/benchmark_backtrack.py

Uses investigation inputs only.
"""

import json
import platform
import statistics
import time
from datetime import datetime
from pathlib import Path

from shapely.geometry import shape

from atlas_science.artifacts import build_artifacts
from atlas_science.backtrack import backtrack
from atlas_science.config import ScientificConfig
from atlas_science.forcing import NetcdfForcingProvider, max_speed
from atlas_science.preflight import PreflightFailed

REPO = Path(__file__).resolve().parents[1]


def main() -> None:
    config = json.loads((REPO / "docs" / "examples" / "scientific-config.json").read_text())
    for folder in sorted((REPO / "data" / "fixtures" / "dev").iterdir()):
        feature = json.loads((folder / "slick.geojson").read_text())
        slick = shape(feature["geometry"])
        observed = datetime.fromisoformat(feature["properties"]["observed_at"])
        field = NetcdfForcingProvider((folder / "forcing.nc").read_bytes()).field
        if max_speed(field, "wind") == 0:
            continue
        try:
            backtrack(field, slick, observed, ScientificConfig.model_validate(config), seed=1)
            break  # the first variable-forcing fixture that passes preflight
        except PreflightFailed:
            continue

    print(f"{platform.machine()}, fixture {folder.name}, 10 members, 12 h, 600 s")
    for per_member in (50, 100, 200):
        config["transport"]["particles_per_member"] = per_member
        validated = ScientificConfig.model_validate(config)
        timings, packaging = [], []
        for _ in range(3):
            started = time.perf_counter()
            result = backtrack(field, slick, observed, validated, seed=1)
            computed = time.perf_counter()
            files = build_artifacts(result, {})
            packaging.append(time.perf_counter() - computed)
            timings.append(computed - started)
        sizes = "  ".join(f"{name} {len(data) / 1e6:.2f} MB" for name, data in files.items())
        grid = result.density.grid
        print(f"particles={10 * per_member:5d}  grid={grid.nx}x{grid.ny}x{len(result.regions)}  "
              f"backtrack {statistics.median(timings):.2f} s  "
              f"artifacts {statistics.median(packaging):.2f} s  "
              f"total size {sum(map(len, files.values())) / 1e6:.2f} MB\n    {sizes}")


if __name__ == "__main__":
    main()
