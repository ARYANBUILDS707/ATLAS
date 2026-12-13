"""The gated backtrack entry point against real PostgreSQL, with development fixtures."""

import hashlib
import json
import uuid

import pytest
from alembic import command
from atlas_science.config import ScientificConfig
from atlas_science.preflight import PreflightFailed
from conftest import CONFIG
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from test_forcing_api import DEVELOPMENT, SOUND, observable, prepared

from atlas_api.config import get_settings
from atlas_api.errors import NotFound, Rejected
from atlas_api.main import create_app
from atlas_api.models import AuditEvent
from atlas_api.services import backtrack as service
from atlas_api.services.eligibility import RunRefused
from atlas_api.storage import LocalArtifactStore

pytestmark = pytest.mark.integration

NAMES = {"origin_slices.nc", "particles.nc", "contours.geojson", "summary.json", "manifest.json"}


@pytest.fixture(scope="module")
def database(databases) -> str:
    name = databases.create()
    command.upgrade(databases.alembic(name), "head")
    return name


@pytest.fixture
def root(tmp_path):
    return tmp_path / "artifacts"


@pytest.fixture
def client(database, root):
    settings = get_settings().model_copy(update={"postgres_db": database, "artifact_root": root})
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def engine(databases, database):
    engine = create_engine(databases.url(database), poolclass=NullPool)
    yield engine
    engine.dispose()


def rows(engine, statement, **parameters):
    with engine.begin() as connection:
        return connection.execute(text(statement), parameters).fetchall()


def review(client, ids, decision):
    response = client.post(f"/api/v1/cases/{ids['case']}/review",
                           json={"slick_id": ids["slick"], "decision": decision})
    assert response.status_code == 200, response.text


def call(engine, root, ids, seed=1, **overrides):
    values = {"case_id": ids["case"], "slick_id": ids["slick"],
              "forcing_asset_id": ids["forcing"]["id"], **overrides}
    return service.backtrack_stored_case(
        engine, LocalArtifactStore(root), *(uuid.UUID(str(v)) for v in values.values()),
        ScientificConfig.model_validate(CONFIG), seed)


def artifacts(root) -> list:
    return sorted(p for p in root.rglob("*") if p.is_file() and "/runs/" in p.as_posix())


def events(engine, ids) -> list[str]:
    return [row[0] for row in rows(
        engine, "SELECT event_type FROM audit_events WHERE case_id = :id ORDER BY created_at",
        id=ids["case"])]


def run_count(engine, ids) -> int:
    return rows(engine, "SELECT count(*) FROM runs WHERE case_id = :id", id=ids["case"])[0][0]


def test_unreviewed_and_rejected_slicks_never_compute(client, engine, root, monkeypatch):
    monkeypatch.setattr(service, "backtrack", lambda *a, **k: pytest.fail("computed"))
    ids = prepared(client)
    with pytest.raises(RunRefused, match="SLICK_NOT_REVIEWED"):
        call(engine, root, ids)
    review(client, ids, "rejected")
    with pytest.raises(RunRefused, match="SLICK_REJECTED"):
        call(engine, root, ids)
    assert events(engine, ids).count("run_refused") == 2
    assert run_count(engine, ids) == 0 and artifacts(root) == []


def test_accepted_slick_gives_published_artifacts_and_an_immutable_run(client, engine, root):
    ids = prepared(client)
    review(client, ids, "accepted")
    run_id = call(engine, root, ids, seed=11)
    files = {p.name: p for p in artifacts(root)}
    assert set(files) == NAMES
    row = rows(engine, "SELECT seed, config_hash, input_snapshot, summary, quality,"
               " decision_state, dependency_versions FROM runs WHERE id = :id", id=run_id)[0]
    assert row.seed == 11 and row.decision_state is None
    assert row.config_hash == ScientificConfig.model_validate(CONFIG).sha256()
    assert row.input_snapshot["forcing_sha256"] == ids["forcing"]["sha256"]
    assert row.quality["normal"] == 73 and "numpy" in row.dependency_versions
    for name, item in row.summary["artifacts"].items():
        data = files[name].read_bytes()
        assert item == {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    summary = json.loads(files["summary.json"].read_bytes())
    assert summary["provenance"] == row.input_snapshot and summary["seed"] == 11
    assert events(engine, ids)[-1] == "backtrack_completed"
    assert rows(engine, "SELECT count(*) FROM jobs")[0][0] == 0
    with pytest.raises(DBAPIError, match="immutable"):
        rows(engine, "UPDATE runs SET seed = 12 WHERE id = :id RETURNING id", id=run_id)


def test_failed_preflight_is_audited_and_publishes_nothing(client, engine, root):
    damaged = next(f for f in DEVELOPMENT if observable(f) == "MISSING_DATA")
    ids = prepared(client, damaged)
    review(client, ids, "accepted")
    with pytest.raises(PreflightFailed):
        call(engine, root, ids)
    assert events(engine, ids)[-1] == "backtrack_refused"
    assert run_count(engine, ids) == 0 and artifacts(root) == []


def test_a_failed_record_removes_every_published_file(client, engine, root, monkeypatch):
    ids = prepared(client)
    review(client, ids, "accepted")
    monkeypatch.setattr(service, "AuditEvent",
                        lambda **values: AuditEvent(**{**values, "event_type": ""}))
    with pytest.raises(DBAPIError):
        call(engine, root, ids)
    assert run_count(engine, ids) == 0 and artifacts(root) == []


def test_rejection_during_computation_publishes_nothing(client, engine, root, monkeypatch):
    ids = prepared(client)
    review(client, ids, "accepted")
    compute = service.backtrack

    def rejected_meanwhile(*args, **kwargs):
        result = compute(*args, **kwargs)
        review(client, ids, "rejected")
        return result

    monkeypatch.setattr(service, "backtrack", rejected_meanwhile)
    with pytest.raises(RunRefused, match="SLICK_REJECTED"):
        call(engine, root, ids)
    assert run_count(engine, ids) == 0 and artifacts(root) == []
    assert events(engine, ids)[-1] == "run_refused"


def test_inputs_from_another_case_and_bad_seeds_are_refused(client, engine, root):
    first, second = prepared(client), prepared(client)
    review(client, first, "accepted")
    with pytest.raises(NotFound):
        call(engine, root, first, forcing_asset_id=second["forcing"]["id"])
    with pytest.raises(NotFound):
        call(engine, root, first, slick_id=second["slick"])
    with pytest.raises(Rejected):
        call(engine, root, first, seed=-1)
    assert artifacts(root) == []


def test_altered_forcing_is_not_used(client, engine, root):
    ids = prepared(client)
    review(client, ids, "accepted")
    path = next(p for p in root.rglob("forcing.nc"))
    path.write_bytes(path.read_bytes() + b"\0")
    with pytest.raises(Rejected, match="checksum"):
        call(engine, root, ids)
    assert artifacts(root) == []


def test_the_sound_fixture_used_here_is_a_development_one():
    assert SOUND.parent.name == "dev"
