"""Integration tests against the ATLAS PostGIS container configured in .env."""

import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import NullPool

from atlas_api.config import get_settings
from atlas_api.main import create_app

pytestmark = pytest.mark.integration

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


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


def test_configured_database_has_no_pending_operations():
    """Extension schemas preinstalled by the image must not show up as differences."""
    config = Config(str(ALEMBIC_INI))
    command.upgrade(config, "head")
    command.check(config)


def test_migration_enables_postgis_on_empty_database(engine):
    name = f"atlas_test_{uuid.uuid4().hex[:8]}"
    url = get_settings().database_url.set(database=name)
    admin = engine.execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}" TEMPLATE template0'))
    target = create_engine(url, poolclass=NullPool)
    postgis = text("SELECT count(*) FROM pg_extension WHERE extname = 'postgis'")
    try:
        config = Config(str(ALEMBIC_INI))
        config.attributes["url"] = url
        with target.connect() as connection:
            assert connection.execute(postgis).scalar_one() == 0

        command.upgrade(config, "head")
        command.upgrade(config, "head")  # repeat is a no-op
        command.check(config)  # no difference between models and database
        command.downgrade(config, "base")
        command.upgrade(config, "head")

        with target.connect() as connection:
            assert connection.execute(postgis).scalar_one() == 1
            tables = set(inspect(connection).get_table_names(schema="public"))
        assert tables == {"alembic_version", "spatial_ref_sys"}
    finally:
        target.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}"'))
