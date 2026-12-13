import csv
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest
import xarray as xr
from shapely.geometry import shape

from atlas_evaluation.generate import SPLITS, Layout

LAYOUT = Layout()


@dataclass
class Fixture:
    split: str
    folder: Path
    truth: dict
    case: dict
    slick: dict
    geometry: object
    ais: list[dict]
    forcing: xr.Dataset

    def when(self, value: str) -> float:
        """Seconds relative to the observation."""
        observed = datetime.fromisoformat(self.case["observation_time"])
        return (datetime.fromisoformat(value) - observed).total_seconds()

    def track(self, vessel_id: str):
        rows = [r for r in self.ais if r["vessel_id"] == vessel_id]
        return (
            [self.when(r["timestamp"]) for r in rows],
            [float(r["lon"]) for r in rows],
            [float(r["lat"]) for r in rows],
        )


def load(split: str, folder: Path) -> Fixture:
    slick = json.loads((folder / "slick.geojson").read_bytes())
    with (folder / "ais.csv").open() as handle:
        ais = list(csv.DictReader(handle))
    with xr.open_dataset(folder / "forcing.nc", engine="scipy") as data:
        forcing = data.load()
    return Fixture(
        split, folder,
        json.loads((LAYOUT.truth / split / folder.name / "truth.json").read_bytes()),
        json.loads((folder / "case.json").read_bytes()),
        slick, shape(slick["geometry"]), ais, forcing,
    )


@pytest.fixture(scope="session")
def fixtures() -> list[Fixture]:
    found = [
        load(split, folder)
        for split in SPLITS
        for folder in sorted((LAYOUT.fixtures / split).glob("*"))
    ]
    assert found, "generate the fixtures first"
    return found
