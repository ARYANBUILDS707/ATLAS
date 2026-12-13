"""Integration tests against the ATLAS PostGIS container configured in .env."""

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import NullPool

from atlas_api.config import get_settings
from atlas_api.main import create_app

pytestmark = pytest.mark.integration

DOMAIN_TABLES = {
    "cases", "assets", "slicks", "ais_points", "runs", "jobs", "candidates", "audit_events",
}


@pytest.fixture
def engine():
    engine = create_engine(get_settings().database_url, poolclass=NullPool)
    yield engine
    engine.dispose()


def test_select_one_and_postgis_version(engine):
    with engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1
        assert "POSTGIS=" in connection.execute(text("SELECT PostGIS_Full_Version()")).scalar_one()


def test_spatial_operation(engine):
    query = text(
        "SELECT ST_Distance(ST_GeogFromText('SRID=4326;POINT(0 0)'),"
        " ST_GeogFromText('SRID=4326;POINT(1 0)'))"
    )
    with engine.connect() as connection:
        # One degree of longitude at the equator on WGS84.
        assert connection.execute(query).scalar_one() == pytest.approx(111319.49, abs=0.1)


def test_readiness_ok():
    response = TestClient(create_app()).get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok", "postgis": "ok"}}


def test_extension_schemas_do_not_appear_as_differences(databases):
    """M0.2 regression (D23), with the image's extensions and search_path."""
    config = databases.alembic(databases.create())
    command.upgrade(config, "head")
    command.check(config)


def test_migrations_apply_to_an_empty_database(databases):
    name = databases.create(image_like=False)
    config = databases.alembic(name)
    target = create_engine(databases.url(name), poolclass=NullPool)
    postgis = text("SELECT count(*) FROM pg_extension WHERE extname = 'postgis'")

    def tables() -> set[str]:
        with target.connect() as connection:
            return set(inspect(connection).get_table_names(schema="public"))

    with target.connect() as connection:
        assert connection.execute(postgis).scalar_one() == 0

    command.upgrade(config, "0001")
    assert tables() == {"alembic_version", "spatial_ref_sys"}
    command.upgrade(config, "head")
    command.upgrade(config, "head")  # repeat is a no-op
    command.check(config)  # no difference between models and database
    command.downgrade(config, "base")
    assert tables() == {"alembic_version", "spatial_ref_sys"}
    command.upgrade(config, "head")

    with target.connect() as connection:
        assert connection.execute(postgis).scalar_one() == 1
    assert DOMAIN_TABLES <= tables()
    target.dispose()
