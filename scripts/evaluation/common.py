"""Shared by the inference-side evaluation scripts. Nothing here may read `evaluation/`."""

import hashlib
import json
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from atlas_api.config import REPO_ROOT, get_settings
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

FIXTURES = REPO_ROOT / "data" / "fixtures"
RESULTS = REPO_ROOT / "docs" / "evaluation"
FREEZE = RESULTS / "freeze.json"
CODE = ("science/src", "backend/src", "scripts/evaluation")  # everything inference runs
SCORER = "evaluation/src"  # hashed at the freeze, checked by the scorer: inference cannot read it


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cases(split: str) -> list[Path]:
    return sorted(p for p in (FIXTURES / split).iterdir() if p.is_dir())


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")


@contextmanager
def throwaway_database(name: str):
    """Create a migrated database of our own and drop it afterwards."""
    if not name.startswith("atlas_eval"):
        raise ValueError("only atlas_eval* databases may be created or dropped here")
    base = get_settings().database_url
    admin = create_engine(base.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    drop = text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    with admin.connect() as connection:
        connection.execute(drop)
        connection.execute(text(f"CREATE DATABASE {name} TEMPLATE template0"))
    try:
        config = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
        config.attributes["url"] = base.set(database=name)
        command.upgrade(config, "head")
        yield get_settings().model_copy(update={"postgres_db": name})
    finally:
        with admin.connect() as connection:
            connection.execute(drop)
        admin.dispose()


def create_and_load(client, folder: Path) -> dict:
    """Case, inputs and an automatic acceptance standing in for the analyst review."""
    case = json.loads((folder / "case.json").read_text())
    manifest = json.loads((folder / "manifest.json").read_text())

    def ok(response, status=201):
        if response.status_code != status:
            raise RuntimeError(f"{response.status_code}: {response.text}")
        return response.json()

    created = ok(client.post("/api/v1/cases", json={
        key: case[key] for key in
        ("title", "bounding_box", "observation_time", "horizon_hours", "data_mode")}))
    url = f"/api/v1/cases/{created['id']}"

    def upload(name, kind, media, **extra):
        return ok(client.post(
            f"{url}/assets", params={"kind": kind, "data_mode": "synthetic", **extra},
            content=(folder / name).read_bytes(), headers={"Content-Type": media}))

    slick = upload("slick.geojson", "slick_geojson", "application/geo+json")
    forcing = upload("forcing.nc", "forcing_nc", "application/x-netcdf",
                     provider=manifest["provider"], product_id="atlas-synthetic/forcing.nc/1",
                     license=manifest["license"])
    upload("ais.csv", "ais_csv", "text/csv")
    slick_id = ok(client.get(f"{url}/slicks"), 200)["items"][0]["id"]
    ok(client.post(f"{url}/review", json={"slick_id": slick_id, "decision": "accepted"}), 200)
    return {"case": created["id"], "slick": slick_id, "forcing": forcing["id"]}
