import socket
from collections.abc import Iterator

import pytest

from atlas_api.config import Settings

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
