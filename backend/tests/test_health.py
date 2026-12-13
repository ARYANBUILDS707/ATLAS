"""Run without a database."""

import time

from conftest import PASSWORD, make_settings
from fastapi.testclient import TestClient

from atlas_api.main import create_app

ORIGIN = "http://localhost:3000"


def client_for(port: int) -> TestClient:
    return TestClient(create_app(make_settings(postgres_port=port)))


def test_liveness_does_not_need_database(closed_port):
    response = client_for(closed_port).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"


def test_readiness_is_503_when_database_refuses(closed_port):
    response = client_for(closed_port).get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable", "postgis": "unavailable"},
    }
    assert response.headers["cache-control"] == "no-store"
    assert PASSWORD not in response.text


def test_readiness_times_out_when_database_hangs(silent_port, caplog):
    client = client_for(silent_port)
    started = time.monotonic()
    response = client.get("/api/v1/health/ready")
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert elapsed < 5, f"took {elapsed:.1f}s"
    assert PASSWORD not in caplog.text


def test_cors_allows_only_local_frontend(closed_port):
    client = client_for(closed_port)
    allowed = client.get("/api/v1/health", headers={"Origin": ORIGIN})
    denied = client.get("/api/v1/health", headers={"Origin": "http://example.com"})
    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-origin" not in denied.headers


def test_password_is_masked_in_settings():
    settings = make_settings()
    assert PASSWORD not in repr(settings)
    assert PASSWORD not in str(settings.database_url)
