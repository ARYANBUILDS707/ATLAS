"""Cases endpoints against real PostgreSQL in a disposable database."""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from atlas_api.config import get_settings
from atlas_api.main import create_app
from atlas_api.models import AuditEvent
from atlas_api.services import cases as case_service

pytestmark = pytest.mark.integration

VALID = {
    "title": "Test case",
    "data_mode": "synthetic",
    "observation_time": "2026-01-01T17:30:00+05:30",
    "horizon_hours": 12,
}
URL = "/api/v1/cases"


@pytest.fixture(scope="module")
def database(databases) -> str:
    """API tests commit, so they get their own database."""
    from alembic import command

    name = databases.create()
    command.upgrade(databases.alembic(name), "head")
    return name


@pytest.fixture
def client(database):
    settings = get_settings().model_copy(update={"postgres_db": database})
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def sql(databases, database):
    engine = create_engine(databases.url(database), poolclass=NullPool)

    def run(statement, **parameters):
        with engine.begin() as connection:
            result = connection.execute(text(statement), parameters)
            return result.fetchall() if result.returns_rows else []

    yield run
    engine.dispose()


def count(sql, table: str) -> int:
    return sql(f"SELECT count(*) FROM {table}")[0][0]


def test_create_then_read_back_in_utc_with_audit_event(client, sql):
    box = {"min_lon": 71.5, "min_lat": 14.5, "max_lon": 72.5, "max_lat": 15.5}
    created = client.post(URL, json={**VALID, "bounding_box": box})
    assert created.status_code == 201, created.text
    body = created.json()
    assert created.headers["location"] == f"{URL}/{body['id']}"
    assert body["observation_time"] == "2026-01-01T12:00:00Z"
    assert body["bounding_box"] == box
    assert datetime.fromisoformat(body["created_at"]).utcoffset().total_seconds() == 0
    assert client.get(f"{URL}/{body['id']}").json() == body

    stored = sql("SELECT observation_time, ST_SRID(bounding_box) FROM cases WHERE id = :id",
                 id=body["id"])
    assert stored[0][0] == datetime(2026, 1, 1, 12, tzinfo=UTC) and stored[0][1] == 4326
    events = sql("SELECT event_type FROM audit_events WHERE case_id = :id", id=body["id"])
    assert [row[0] for row in events] == ["case_created"]


@pytest.mark.parametrize(
    "change",
    [
        {"observation_time": "2026-01-01T12:00:00"},  # no timezone
        {"observation_time": "yesterday"},
        {"horizon_hours": 0},
        {"horizon_hours": 24.5},
        {"horizon_hours": None},
        {"title": "   "},
        {"title": "a\u0000b"},
        {"title": "x" * 201},
        {"data_mode": "fake"},
        {"storage_path": "/etc/passwd"},
        {"bounding_box": {"min_lon": 0, "min_lat": 0, "max_lon": 1, "max_lat": 91}},
        {"bounding_box": {"min_lon": 179, "min_lat": 0, "max_lon": -179, "max_lat": 1}},
    ],
)
def test_invalid_input_is_a_structured_422_and_stores_nothing(client, sql, change):
    before = count(sql, "cases")
    response = client.post(URL, json={**VALID, **change})
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error" and error["details"]
    assert "/etc/passwd" not in response.text
    assert count(sql, "cases") == before


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_numbers_are_rejected(client, literal):
    raw = ('{"title":"t","data_mode":"synthetic","observation_time":"2026-01-01T00:00:00Z",'
           f'"horizon_hours":{literal}}}')
    response = client.post(URL, content=raw, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_missing_record_and_malformed_id(client):
    missing = client.get(f"{URL}/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.json() == {
        "error": {"code": "not_found", "message": "case not found", "details": []}
    }
    assert client.get(f"{URL}/not-a-uuid").status_code == 422


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1"])
def test_pagination_is_bounded(client, query):
    assert client.get(f"{URL}?{query}").status_code == 422


def test_pagination_is_stable_when_creation_times_tie(client, sql):
    for _ in range(5):
        sql("INSERT INTO cases (title, data_mode, observation_time, horizon_hours, created_at)"
            " VALUES ('tie', 'synthetic', now(), 1, '2030-01-01T00:00:00Z')")
    pages = [client.get(f"{URL}?limit=2&offset={offset}").json() for offset in (0, 2, 4)]
    ids = [item["id"] for page in pages for item in page["items"]][:5]
    expected = [str(row[0]) for row in
                sql("SELECT id FROM cases WHERE title = 'tie' ORDER BY id DESC")]
    assert ids == expected
    assert pages[0]["total"] == count(sql, "cases")
    assert client.get(URL).json()["limit"] == 50


def test_failed_audit_write_rolls_back_the_case(client, sql, monkeypatch):
    monkeypatch.setattr(
        case_service, "AuditEvent",
        lambda **values: AuditEvent(**{**values, "event_type": ""}),
    )
    before = count(sql, "cases")
    response = client.post(URL, json=VALID)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"
    assert "audit_events" not in response.text
    assert count(sql, "cases") == before


def test_database_outage_is_a_structured_503(closed_port):
    settings = get_settings().model_copy(update={"postgres_port": closed_port})
    client = TestClient(create_app(settings), raise_server_exceptions=False)
    for response in (client.post(URL, json=VALID), client.get(URL)):
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "database_unavailable"
        assert settings.postgres_password.get_secret_value() not in response.text


def test_title_correction_is_audited_and_changes_nothing_else(client, sql):
    body = client.post(URL, json=VALID).json()
    renamed = client.patch(f"{URL}/{body['id']}", json={"title": "Corrected title"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json() == {**body, "title": "Corrected title"}
    events = sql("SELECT event_type, details FROM audit_events WHERE case_id = :id "
                 "ORDER BY created_at", id=body["id"])
    assert [e[0] for e in events] == ["case_created", "case_renamed"]
    assert events[1][1] == {"old_title": body["title"], "new_title": "Corrected title"}
    assert client.patch(f"{URL}/{body['id']}", json={"title": " "}).status_code == 422
    assert client.patch(f"{URL}/{body['id']}",
                        json={"title": "x", "horizon_hours": 1}).status_code == 422
    assert client.patch(f"{URL}/00000000-0000-0000-0000-000000000000",
                        json={"title": "x"}).status_code == 404
