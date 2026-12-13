"""The committed investigation inputs satisfy the M0.3 contracts and database constraints."""

import csv
import json
from pathlib import Path

import factories as make
import pytest
from sqlalchemy import text

from atlas_api.config import REPO_ROOT
from atlas_api.schemas.cases import CaseCreate
from atlas_api.schemas.records import AisObservation, AssetMetadata, SlickObservation
from atlas_api.storage import ASSET_FILENAMES

FOLDERS = sorted((REPO_ROOT / "data" / "fixtures").glob("*/*"))
KINDS = {name: kind for kind, name in ASSET_FILENAMES.items()}


def read(folder: Path, name: str) -> dict:
    return json.loads((folder / name).read_bytes())


def slick_observation(folder: Path) -> SlickObservation:
    feature = read(folder, "slick.geojson")
    return SlickObservation(
        geometry=feature["geometry"],
        observed_at=feature["properties"]["observed_at"],
        source=feature["properties"]["source"],
    )


def test_fixtures_exist():
    assert FOLDERS


@pytest.mark.parametrize("folder", FOLDERS, ids=lambda f: f"{f.parent.name}-{f.name}")
def test_inputs_match_the_api_contracts(folder):
    case = read(folder, "case.json")
    accepted = {key: case[key] for key in CaseCreate.model_fields}
    CaseCreate.model_validate(accepted)
    slick_observation(folder)

    for item in read(folder, "manifest.json")["files"]:
        AssetMetadata(
            kind=KINDS[item["name"]], data_mode="synthetic", sha256=item["sha256"],
            size_bytes=item["bytes"], media_type=item["media_type"], provider="atlas-synthetic",
            product_id=item["product_id"],
        )

    with (folder / "ais.csv").open() as handle:
        for row in csv.DictReader(handle):
            AisObservation(
                vessel_id=row["vessel_id"], observed_at=row["timestamp"],
                position={"lon": row["lon"], "lat": row["lat"]},
                sog_knots=row["sog_knots"] or None, cog_degrees=row["cog_degrees"] or None,
                source_id=row["source_id"],
            )


@pytest.mark.integration
def test_every_slick_satisfies_the_database_geometry_constraints(db):
    for number, folder in enumerate(FOLDERS):
        owner = make.case(db, title=folder.name)
        geometry = json.dumps(read(folder, "slick.geojson")["geometry"])
        value = db.execute(text("SELECT ST_AsEWKT(ST_GeomFromGeoJSON(:g))"), {"g": geometry})
        make.slick(db, owner, geometry=value.scalar_one(), version=1)
    assert number + 1 == len(FOLDERS)
