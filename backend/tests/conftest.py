import copy
import socket
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from atlas_api.config import Settings, get_settings

PASSWORD = "unit-test-password"


def make_settings(**overrides) -> Settings:
    values = {"postgres_password": PASSWORD, "postgres_host": "127.0.0.1", **overrides}
    return Settings(_env_file=None, **values)


@pytest.fixture
def closed_port() -> int:
    with socket.socket() as probe_socket:
        probe_socket.bind(("127.0.0.1", 0))
        return probe_socket.getsockname()[1]


@pytest.fixture
def silent_port() -> Iterator[int]:
    """Accepts TCP connections but never answers, like a hung database."""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        yield server.getsockname()[1]


ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def alembic_config(url) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["url"] = url
    return config


class DisposableDatabases:
    """Creates uniquely named test databases and drops only the ones it created."""

    def __init__(self) -> None:
        self.created: list[str] = []
        self.session_token = uuid.uuid4().hex[:8]
        self.admin = create_engine(
            get_settings().database_url, poolclass=NullPool, isolation_level="AUTOCOMMIT"
        )

    def create(self, image_like: bool = True) -> str:
        name = f"atlas_test_{self.session_token}_{len(self.created)}"
        with self.admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}" TEMPLATE template0'))
        self.created.append(name)
        if image_like:
            self._add_image_extensions(name)
        return name

    def _add_image_extensions(self, name: str) -> None:
        """Reproduce what the image installs into its default database, including search_path."""
        engine = create_engine(self.url(name), poolclass=NullPool)
        with engine.begin() as connection:
            for extension in (
                "postgis",
                "postgis_topology",
                "fuzzystrmatch",
                "postgis_tiger_geocoder",
            ):
                connection.execute(text(f"CREATE EXTENSION {extension}"))
            connection.execute(
                text(f'ALTER DATABASE "{name}" SET search_path = "$user", public, topology, tiger')
            )
        engine.dispose()

    def url(self, name: str):
        return get_settings().database_url.set(database=name)

    def alembic(self, name: str) -> Config:
        assert name in self.created, "migrations in tests may only target disposable databases"
        return alembic_config(self.url(name))

    def drop_all(self) -> None:
        with self.admin.connect() as connection:
            for name in self.created:
                connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        self.admin.dispose()


@pytest.fixture(scope="session")
def databases() -> Iterator[DisposableDatabases]:
    registry = DisposableDatabases()
    try:
        yield registry
    finally:
        registry.drop_all()


@pytest.fixture(scope="session")
def migrated(databases) -> str:
    name = databases.create()
    command.upgrade(databases.alembic(name), "head")
    return name


@pytest.fixture
def db(databases, migrated) -> Iterator[Session]:
    """A session whose changes are rolled back after the test."""
    engine = create_engine(
        databases.url(migrated), poolclass=NullPool, connect_args={"options": "-c timezone=UTC"}
    )
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()
    engine.dispose()


# Values from V3 and the approved clarifications, stated here as test input, not as defaults.
CONFIG = {
    "schema_version": "1.2",
    "transport": {
        "horizon_hours": 12, "integration_step_s": 600, "members": 10,
        "particles_per_member": 100, "windage_min": 0.01, "windage_max": 0.04,
        "current_bias_sigma_ms": 0.10, "current_bias_bound_ms": 0.30,
        "diffusivity_min_m2_s": 1, "diffusivity_max_m2_s": 10,
        "diffusivity_distribution": "uniform",
        "interpolation_margin_cells": 1, "stochastic_margin_sigmas": 5,
    },
    "density": {"grid_cell_m": 1000, "smoothing_m": 0, "mass_region_levels": [0.5, 0.9]},
    "matching": {
        "interval_s": 600, "tolerance_radius_m": 1000, "max_gap_minutes": 30,
        "max_speed_knots": 40,
    },
    "scoring": {
        "peak_weight": 0.75, "support_weight": 0.25, "support_window_minutes": 20,
        "preliminary_weight": 0.6, "forward_weight": 0.4,
    },
    "gates": {
        "survival_degraded_below": 0.8, "survival_invalid_below": 0.5,
        "min_local_coverage": 0.5, "min_preliminary_score": 0.2, "min_forward_score": 0.1,
        "ambiguity_margin": 0.1, "min_usable_origin_fraction": 0.5, "min_support_bins": 2,
    },
    "forward": {
        "initial_candidates": 3, "max_candidates": 5, "release_bins_per_candidate": 2,
        "release_bin_separation_minutes": 30, "moving_release_minutes": 30,
        "particles_per_hypothesis": 200,
    },
    "sensitivity": {
        "final_weight_pairs": [[0.6, 0.4], [0.4, 0.6], [0.8, 0.2]],
        "tolerance_radii_m": [500, 1000, 2000], "peak_only": True,
    },
}


@pytest.fixture
def config_data() -> dict:
    return copy.deepcopy(CONFIG)
