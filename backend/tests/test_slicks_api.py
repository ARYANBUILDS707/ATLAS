"""Slick intake, review and the eligibility gate against real PostgreSQL (disposable database)."""

import hashlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from atlas_science.geometry import characterize, parse_geometry
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from atlas_api.api.v1.assets import UPLOADS
from atlas_api.config import REPO_ROOT, get_settings
from atlas_api.errors import NotFound
from atlas_api.main import create_app
from atlas_api.models import AuditEvent, DataMode
from atlas_api.services import slicks as slick_service
from atlas_api.services.eligibility import RefusalReason, RunRefused, require_eligible_slick
from atlas_api.storage import LocalArtifactStore

pytestmark = pytest.mark.integration

WHEN = "2026-01-01T12:00:00Z"
RING = [[72.0, 15.0], [72.03, 15.0], [72.03, 15.01], [72.0, 15.01], [72.0, 15.0]]
HOLE = [[72.01, 15.003], [72.02, 15.003], [72.02, 15.007], [72.01, 15.007], [72.01, 15.003]]
GEO = {"Content-Type": "application/geo+json"}
MAX_UPLOAD_BYTES = UPLOADS["slick_geojson"][1]


def feature(geometry=None, **properties) -> bytes:
    geometry = geometry or {"type": "Polygon", "coordinates": [RING]}
    properties = {"observed_at": WHEN, "source": "test polygon", **properties}
    return json.dumps({"type": "Feature", "geometry": geometry, "properties": properties}).encode()


@pytest.fixture(scope="module")
def database(databases) -> str:
    name = databases.create()
    command.upgrade(databases.alembic(name), "head")
    return name


@pytest.fixture
def root(tmp_path):
    return tmp_path / "artifacts"


@pytest.fixture
def settings(database, root):
    return get_settings().model_copy(update={"postgres_db": database, "artifact_root": root})


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def engine(databases, database):
    engine = create_engine(databases.url(database), poolclass=NullPool)
    yield engine
    engine.dispose()


@pytest.fixture
def sql(engine):
    def run(statement, **parameters):
        with engine.begin() as connection:
            result = connection.execute(text(statement), parameters)
            return result.fetchall() if result.returns_rows else []

    return run


def new_case(client, mode="synthetic", when=WHEN) -> str:
    response = client.post("/api/v1/cases", json={
        "title": "t", "data_mode": mode, "observation_time": when, "horizon_hours": 12})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def upload(client, case_id, body=None, headers=GEO, **params):
    params = {"kind": "slick_geojson", "data_mode": "synthetic", **params}
    return client.post(f"/api/v1/cases/{case_id}/assets", params=params,
                       content=feature() if body is None else body, headers=headers)


def uploaded(client, **kwargs) -> tuple[str, dict]:
    case_id = new_case(client)
    response = upload(client, case_id, **kwargs)
    assert response.status_code == 201, response.text
    return case_id, response.json()


def review(client, case_id, slick_id, decision, **extra):
    return client.post(f"/api/v1/cases/{case_id}/review",
                       json={"slick_id": slick_id, "decision": decision, **extra})


def files(root) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def stored(sql, case_id) -> tuple[int, int, int]:
    return tuple(
        sql(f"SELECT count(*) FROM {table} WHERE case_id = :id", id=case_id)[0][0]
        for table in ("assets", "slicks", "audit_events")
    )


def events(sql, case_id) -> list[tuple[str, dict]]:
    rows = sql("SELECT event_type, details FROM audit_events WHERE case_id = :id"
               " ORDER BY created_at, id", id=case_id)
    return [tuple(row) for row in rows]


def test_upload_persists_original_bytes_geometry_metrics_and_audit(client, sql, root):
    body = feature(processing={"note": "kept in the original"})
    case_id = new_case(client)
    response = upload(client, case_id, body, provider="p", product_id="id-1", license="l",
                      sha256=hashlib.sha256(body).hexdigest())
    assert response.status_code == 201, response.text
    slick = response.json()
    assert response.headers["location"] == f"/api/v1/cases/{case_id}/slicks/{slick['id']}"
    assert slick["version"] == 1 and slick["review_status"] == "pending"
    assert slick["observed_at"] == WHEN and slick["source"] == "test polygon"
    assert slick["data_mode"] == "synthetic" and slick["provider"] == "p"
    assert slick["geometry"]["coordinates"] == [RING]  # exact, not rounded or reoriented
    expected = characterize(parse_geometry({"type": "Polygon", "coordinates": [RING]}))
    assert slick["metrics"] == expected.model_dump(mode="json")

    key = f"cases/{case_id}/assets/{slick['asset_id']}/slick.geojson"
    assert files(root) == [key] and (root / key).read_bytes() == body
    row = sql("SELECT storage_key, sha256, size_bytes, media_type FROM assets WHERE id = :id",
              id=slick["asset_id"])[0]
    assert tuple(row) == (key, hashlib.sha256(body).hexdigest(), len(body), "application/geo+json")
    geometry = sql("SELECT ST_SRID(geometry), ST_IsValid(geometry), ST_NPoints(geometry)"
                   " FROM slicks WHERE id = :id", id=slick["id"])[0]
    assert tuple(geometry) == (4326, True, 5)
    assert [e[0] for e in events(sql, case_id)] == ["case_created", "slick_uploaded"]
    assert client.get(f"/api/v1/cases/{case_id}/slicks/{slick['id']}").json() == slick


def test_multipolygon_with_hole_and_new_versions(client):
    case_id = new_case(client)
    assert upload(client, case_id).status_code == 201
    second = [[[x + 0.1, y] for x, y in RING]]
    multi = {"type": "MultiPolygon", "coordinates": [[RING, HOLE], second]}
    response = upload(client, case_id, feature(multi))
    assert response.status_code == 201, response.text
    assert response.json()["version"] == 2
    assert response.json()["metrics"]["part_count"] == 2
    assert response.json()["metrics"]["hole_count"] == 1
    listed = client.get(f"/api/v1/cases/{case_id}/slicks").json()
    assert [item["version"] for item in listed["items"]] == [1, 2] and listed["total"] == 2
    assert client.get(f"/api/v1/cases/{case_id}/slicks?limit=101").status_code == 422


def test_concurrent_uploads_get_distinct_versions(client, settings, engine):
    case_id = uuid.UUID(new_case(client))
    store = LocalArtifactStore(settings.artifact_root)
    provenance = slick_service.Provenance(DataMode.SYNTHETIC)

    def intake(number):
        with Session(engine) as session:
            return slick_service.SlickService(session, store).intake(
                case_id, feature(source=f"s{number}"), provenance).version

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(intake, range(4))) == [1, 2, 3, 4]


BOWTIE = {"type": "Polygon",
          "coordinates": [[[72, 15], [72.1, 15.1], [72.1, 15], [72, 15.15], [72, 15]]]}


@pytest.mark.parametrize(
    ("code", "body", "params"),
    [
        ("invalid_geometry", feature(BOWTIE), {}),
        ("invalid_geometry", feature({"type": "Point", "coordinates": [72, 15]}), {}),
        ("invalid_geometry", feature({"type": "Polygon", "coordinates": [RING[:-1]]}), {}),
        ("validation_error", b"not json", {}),
        ("validation_error", b"\xff\xfe", {}),
        ("validation_error", b"[" * 200_000, {}),
        ("validation_error", feature().replace(b"72.03", b"NaN"), {}),
        ("validation_error", json.dumps({"type": "Polygon", "coordinates": [RING]}).encode(), {}),
        ("validation_error", feature(observed_at="2026-01-01T12:00:00"), {}),
        ("validation_error", feature(observed_at="2026-01-01T13:00:00Z"), {}),
        ("validation_error", feature(source=""), {}),
        ("validation_error", feature(source="a\u0000b"), {}),
        ("validation_error", feature(crs="EPSG:3857"), {}),
        ("validation_error", feature(), {"data_mode": "real"}),
        ("validation_error", feature(), {"sha256": "0" * 64}),
        ("validation_error", feature(), {"kind": "manifest_json"}),  # not supported
    ],
)
def test_rejected_uploads_store_nothing(client, sql, root, code, body, params):
    case_id = new_case(client)
    response = upload(client, case_id, body, **params)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == code
    assert stored(sql, case_id) == (0, 0, 1) and files(root) == []


def test_size_and_media_type_limits(client, sql, root):
    case_id = new_case(client)
    large = upload(client, case_id, b" " * (MAX_UPLOAD_BYTES + 1))
    assert large.status_code == 413 and large.json()["error"]["code"] == "payload_too_large"
    plain = upload(client, case_id, headers={"Content-Type": "text/plain"})
    assert plain.status_code == 415
    assert stored(sql, case_id) == (0, 0, 1) and files(root) == []


def test_client_text_never_becomes_a_path(client, root):
    case_id, slick = uploaded(client, provider="../../etc/passwd", storage_path="/tmp/x")
    assert files(root) == [f"cases/{case_id}/assets/{slick['asset_id']}/slick.geojson"]


def test_data_modes(client):
    assert upload(client, new_case(client, "mixed"), data_mode="real").status_code == 201
    assert upload(client, new_case(client, "real"), data_mode="real").status_code == 201
    assert upload(client, new_case(client, "real")).status_code == 422


def test_identical_upload_is_a_conflict(client, sql, root):
    case_id, _ = uploaded(client)
    response = upload(client, case_id)
    assert response.status_code == 409
    assert stored(sql, case_id) == (1, 1, 2) and len(files(root)) == 1


def test_unknown_case(client, root):
    assert upload(client, uuid.uuid4()).status_code == 404
    assert client.get(f"/api/v1/cases/{uuid.uuid4()}/slicks").status_code == 404
    assert files(root) == []


def test_failed_database_write_leaves_no_rows_and_no_file(client, sql, root, monkeypatch):
    case_id = new_case(client)
    monkeypatch.setattr(slick_service, "AuditEvent",
                        lambda **values: AuditEvent(**{**values, "event_type": ""}))
    assert upload(client, case_id).status_code == 409
    assert stored(sql, case_id) == (0, 0, 1) and files(root) == []


def test_review_transitions_and_audit(client, sql):
    case_id, slick = uploaded(client)
    accepted = review(client, case_id, slick["id"], "accepted", notes="looks like a slick")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["review_status"] == "accepted" and accepted.json()["reviewed_at"]
    assert review(client, case_id, slick["id"], "accepted").status_code == 409
    assert review(client, case_id, slick["id"], "pending").status_code == 422
    assert review(client, case_id, slick["id"], "rejected").json()["review_status"] == "rejected"
    reviews = [details for kind, details in events(sql, case_id) if kind == "slick_reviewed"]
    assert [(d["from"], d["to"]) for d in reviews] == [
        ("pending", "accepted"), ("accepted", "rejected")]
    assert reviews[0]["notes"] == "looks like a slick"
    assert review(client, case_id, str(uuid.uuid4()), "accepted").status_code == 404
    plain = client.post(f"/api/v1/cases/{case_id}/review", headers={"Content-Type": "text/plain"},
                        content=json.dumps({"slick_id": slick["id"], "decision": "accepted"}))
    assert plain.status_code == 422


def test_another_case_cannot_see_or_review_a_slick(client, sql):
    case_id, slick = uploaded(client)
    other = new_case(client)
    assert client.get(f"/api/v1/cases/{other}/slicks/{slick['id']}").status_code == 404
    assert review(client, other, slick["id"], "accepted").status_code == 404
    assert client.get(f"/api/v1/cases/{other}/slicks").json()["total"] == 0
    assert client.get(f"/api/v1/cases/{case_id}/slicks/{slick['id']}").json()[
        "review_status"] == "pending"
    assert stored(sql, other) == (0, 0, 1)


def test_gate_refuses_until_accepted_and_records_each_attempt(client, engine, sql):
    case_id, slick = uploaded(client)
    ids = uuid.UUID(case_id), uuid.UUID(slick["id"])

    def refusal() -> RefusalReason:
        with pytest.raises(RunRefused) as error:
            require_eligible_slick(engine, *ids)
        return error.value.reason

    assert refusal() is RefusalReason.SLICK_NOT_REVIEWED
    review(client, case_id, slick["id"], "accepted")
    assert require_eligible_slick(engine, *ids).id == ids[1]
    review(client, case_id, slick["id"], "rejected")
    assert refusal() is RefusalReason.SLICK_REJECTED

    refused = [details for kind, details in events(sql, case_id) if kind == "run_refused"]
    assert [d["reason"] for d in refused] == ["SLICK_NOT_REVIEWED", "SLICK_REJECTED"]
    for table in ("runs", "jobs"):  # a refusal is not a run and produces no decision
        assert sql(f"SELECT count(*) FROM {table}")[0][0] == 0


def test_gate_does_not_cross_cases(client, engine, sql):
    _, slick = uploaded(client)
    other = new_case(client)
    with pytest.raises(NotFound):
        require_eligible_slick(engine, uuid.UUID(other), uuid.UUID(slick["id"]))
    assert [kind for kind, _ in events(sql, other)] == ["case_created"]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE slicks SET geometry = ST_Translate(geometry, 0.001, 0) WHERE id = :slick",
        "UPDATE slicks SET observed_at = now() WHERE id = :slick",
        "UPDATE slicks SET source = 'changed' WHERE id = :slick",
        "UPDATE slicks SET metrics = '{}'::jsonb WHERE id = :slick",
        "UPDATE slicks SET version = 9 WHERE id = :slick",
        "DELETE FROM slicks WHERE id = :slick",
        "UPDATE assets SET sha256 = repeat('0', 64) WHERE id = :asset",
        "DELETE FROM assets WHERE id = :asset",
    ],
)
def test_stored_observations_cannot_be_overwritten(client, sql, statement):
    _, slick = uploaded(client)
    with pytest.raises(DBAPIError, match="cannot be"):
        sql(statement, slick=slick["id"], asset=slick["asset_id"])


DEVELOPMENT = sorted((REPO_ROOT / "data" / "fixtures" / "dev").glob("*"))


@pytest.mark.parametrize("folder", DEVELOPMENT, ids=lambda f: f.name)
def test_development_fixture_through_the_real_api(client, root, folder):
    case = json.loads((folder / "case.json").read_bytes())
    manifest = json.loads((folder / "manifest.json").read_bytes())
    listed = {item["name"]: item for item in manifest["files"]}["slick.geojson"]
    case_id = new_case(client, when=case["observation_time"])
    body = (folder / "slick.geojson").read_bytes()

    response = upload(client, case_id, body, sha256=listed["sha256"], provider="atlas-synthetic",
                      product_id=listed["product_id"])
    assert response.status_code == 201, response.text
    metrics = response.json()["metrics"]
    assert 0.1 < metrics["area_km2"] < 100 and 0 < metrics["compactness"] <= 1
    assert (metrics["orientation_deg"] is None) == (metrics["axis_ratio"] < 1.2)
    assert (root / files(root)[0]).read_bytes() == body


def test_there_are_twelve_development_fixtures():
    assert len(DEVELOPMENT) == 12
