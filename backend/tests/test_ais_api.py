"""AIS intake, retrieval and stored-run correlation against real PostgreSQL."""

import csv
import hashlib
import io
import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from test_backtrack_service import call, review
from test_forcing_api import DEVELOPMENT, observable, prepared

from atlas_api.config import get_settings
from atlas_api.errors import NotFound, Rejected
from atlas_api.main import create_app
from atlas_api.models import AuditEvent
from atlas_api.repositories.tracks import relevant_tracks
from atlas_api.services import ais as ais_service
from atlas_api.services import correlate as correlate_service
from atlas_api.services.eligibility import RunRefused
from atlas_api.storage import LocalArtifactStore

pytestmark = pytest.mark.integration

HEADER = "vessel_id,timestamp,lon,lat,sog_knots,cog_degrees,source_id\n"
SOUND = [f for f in DEVELOPMENT if observable(f) == "none"]
WHEN = datetime(2026, 1, 1, 12, tzinfo=UTC)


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


def new_case(client, mode="synthetic") -> str:
    response = client.post("/api/v1/cases", json={
        "title": "t", "data_mode": mode, "observation_time": WHEN.isoformat(),
        "horizon_hours": 12})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def upload(client, case_id, body, headers=None, **params):
    params = {"kind": "ais_csv", "data_mode": "synthetic", **params}
    return client.post(f"/api/v1/cases/{case_id}/assets", params=params, content=body,
                       headers=headers or {"Content-Type": "text/csv"})


def line(vessel="v", minutes=0, lon=72.0, lat=15.0, extra="", source="s") -> str:
    stamp = (WHEN - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{vessel},{stamp},{lon},{lat},{extra or ','},{source}\n"


def file(*lines) -> bytes:
    return (HEADER + "".join(lines)).encode()


def statuses(engine, case_id):
    return [tuple(row) for row in rows(
        engine, "SELECT vessel_id, status, quarantine_reason, ST_X(position) FROM ais_points"
        " WHERE case_id = :id ORDER BY vessel_id, ST_X(position) NULLS LAST, status", id=case_id)]


def test_upload_labels_every_row_and_preserves_the_original(client, engine, root):
    case_id = new_case(client)
    body = file(
        line("0007", extra="12.5,90"), line("0007", extra="12.5,90"),  # exact duplicate
        line("b", lon=72.1), line("b", lon=72.2),  # conflict
        line("c", lon=999), line("", lon=72.0),  # impossible position; no vessel ID
    )
    response = upload(client, case_id, body, sha256=hashlib.sha256(body).hexdigest(),
                      provider="p", license="l")
    assert response.status_code == 201, response.text
    summary = response.json()["summary"]
    assert (summary["accepted"], summary["duplicate"], summary["quarantined"],
            summary["rejected"]) == (1, 1, 3, 1)
    assert summary["rejected_rows"][0]["line"] == 7
    assert statuses(engine, case_id) == [
        ("0007", "accepted", None, 72.0), ("0007", "duplicate", None, 72.0),
        ("b", "quarantined", "conflicting_position", 72.1),
        ("b", "quarantined", "conflicting_position", 72.2),
        ("c", "quarantined", "invalid_position", None),
    ]
    stored = next(root.rglob("ais.csv"))
    assert stored.read_bytes() == body
    raw = rows(engine, "SELECT raw_record FROM ais_points WHERE case_id = :id AND vessel_id = 'c'",
               id=case_id)[0][0]
    assert raw["lon"] == "999"
    events = rows(engine, "SELECT event_type, details FROM audit_events WHERE case_id = :id"
                  " ORDER BY created_at DESC LIMIT 1", id=case_id)[0]
    assert events[0] == "ais_uploaded" and events[1]["quarantined"] == 3
    point = rows(engine, "SELECT observed_at, ST_SRID(position), sog_knots, source_id FROM"
                 " ais_points WHERE case_id = :id AND status = 'accepted'", id=case_id)[0]
    assert tuple(point) == (WHEN, 4326, 12.5, "s")


def test_later_files_never_overwrite_earlier_observations(client, engine):
    case_id = new_case(client)
    assert upload(client, case_id, file(line(minutes=10), line(minutes=20))).status_code == 201
    before = rows(engine, "SELECT id, ST_AsEWKB(position), observed_at, source_id FROM ais_points"
                  " WHERE case_id = :id ORDER BY observed_at", id=case_id)
    second = upload(client, case_id, file(line(minutes=10, source="t"),
                                          line(minutes=20, lon=72.5)))
    assert second.json()["summary"]["relabelled"] == 1
    assert statuses(engine, case_id) == [
        ("v", "accepted", None, 72.0), ("v", "duplicate", None, 72.0),
        ("v", "quarantined", "conflicting_position", 72.0),
        ("v", "quarantined", "conflicting_position", 72.5),
    ]
    after = rows(engine, "SELECT id, ST_AsEWKB(position), observed_at, source_id FROM ais_points"
                 " WHERE id = ANY(:ids) ORDER BY observed_at", ids=[r[0] for r in before])
    assert [tuple(r) for r in after] == [tuple(r) for r in before]  # only the label moved
    third = upload(client, case_id, file(line(minutes=20, source="u")))
    assert third.json()["summary"]["quarantined"] == 1  # the disputed instant stays disputed


@pytest.mark.parametrize(
    ("status", "body", "kwargs"),
    [
        (422, b"not,a,valid,header\n1,2,3,4\n", {}),
        (422, b"\xff\xfe", {}),
        (422, file(line()), {"data_mode": "real"}),
        (422, file(line()), {"sha256": "0" * 64}),
        (415, file(line()), {"headers": {"Content-Type": "text/plain"}}),
    ],
)
def test_rejected_uploads_store_nothing(client, engine, root, status, body, kwargs):
    case_id = new_case(client)
    assert upload(client, case_id, body, **kwargs).status_code == status
    assert statuses(engine, case_id) == [] and list(root.rglob("*.csv")) == []


def test_duplicate_file_and_failed_write(client, engine, root, monkeypatch):
    case_id = new_case(client)
    assert upload(client, case_id, file(line())).status_code == 201
    assert upload(client, case_id, file(line())).status_code == 409
    monkeypatch.setattr(ais_service, "AuditEvent",
                        lambda **values: AuditEvent(**{**values, "event_type": ""}))
    other = new_case(client)
    assert upload(client, other, file(line())).status_code == 409
    assert statuses(engine, other) == [] and len(list(root.rglob("*.csv"))) == 1


def test_bulk_upload(client, engine):
    case_id = new_case(client)
    body = file(*(line(f"v{n % 200}", minutes=n // 200 * 0.5, lon=72 + n % 200 / 1000)
                  for n in range(20_000)))
    started = time.perf_counter()
    response = upload(client, case_id, body)
    elapsed = time.perf_counter() - started
    assert response.status_code == 201, response.text
    assert response.json()["summary"]["accepted"] == 20_000 and elapsed < 30
    print(f"\n20000 rows in {elapsed:.2f} s")


def test_retrieval_keeps_crossing_and_bracketing_reports(client, engine):
    case_id = new_case(client)
    body = file(
        line("inside", 60), line("inside", 130),  # the second is a bracket before the window
        line("crossing", 30, lon=70.0), line("crossing", 50, lon=74.0),  # both ends outside
        line("too_slow", 20, lon=70.0), line("too_slow", 90, lon=74.0),  # gap too long
        line("far", 30, lon=80.0), line("far", 40, lon=80.1),
        line("old", 600),
    )
    assert upload(client, case_id, body).status_code == 201
    with Session(engine) as session:
        records, asset_ids = relevant_tracks(
            session, uuid.UUID(case_id), (71.0, 14.0, 73.0, 16.0),
            WHEN - timedelta(hours=2), WHEN, timedelta(minutes=30))
    assert sorted({r.vessel_id for r in records}) == ["crossing", "inside"]
    assert len(records) == 4 and len(asset_ids) == 1
    assert [r.observed_at for r in records if r.vessel_id == "inside"] == [
        WHEN - timedelta(minutes=130), WHEN - timedelta(minutes=60)]


def test_the_retrieval_indexes_exist_and_are_usable(engine):
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL enable_seqscan = off"))
        spatial = connection.execute(text(
            "EXPLAIN SELECT 1 FROM ais_points WHERE position && "
            "ST_MakeEnvelope(71, 14, 73, 16, 4326)")).fetchall()
        temporal = connection.execute(text(
            "EXPLAIN SELECT 1 FROM ais_points WHERE case_id = gen_random_uuid()"
            " AND vessel_id = 'x' AND observed_at < now()")).fetchall()
    assert "ix_ais_points_position_gist" in str(spatial)
    assert "ix_ais_points_case_vessel_time" in str(temporal) or "uq_ais_points" in str(temporal)


def backtracked(client, engine, root, folder) -> tuple[dict, uuid.UUID]:
    ids = prepared(client, folder)
    case = json.loads((folder / "case.json").read_bytes())
    assert case["data_mode"] == "synthetic"
    response = upload(client, ids["case"], (folder / "ais.csv").read_bytes())
    assert response.status_code == 201, response.text
    assert response.json()["summary"]["rejected"] == 0
    review(client, ids, "accepted")
    return ids, call(engine, root, ids)


def correlate(engine, root, ids, run_id):
    return correlate_service.correlate_stored_run(
        engine, LocalArtifactStore(root), uuid.UUID(ids["case"]), run_id)


def evidence(root, run_id) -> dict:
    return json.loads(next(root.rglob(f"{run_id}/ais_evidence.json")).read_bytes())


@pytest.mark.parametrize("folder", SOUND, ids=lambda f: f.name)
def test_development_fixture_end_to_end(client, engine, root, folder):
    ids, run_id = backtracked(client, engine, root, folder)
    started = time.perf_counter()
    count = correlate(engine, root, ids, run_id)
    elapsed = time.perf_counter() - started
    document = evidence(root, run_id)
    assert count == len(document["vessels"]) > 0 and elapsed < 30
    reports = list(csv.DictReader(io.StringIO((folder / "ais.csv").read_text())))
    assert {v["vessel_id"] for v in document["vessels"]} <= {r["vessel_id"] for r in reports}
    for vessel in document["vessels"]:
        assert len(vessel["samples"]) == 73
        for sample in vessel["samples"]:
            available = sample["status"] != "UNAVAILABLE"
            assert (sample["lon"] is None) != available
            assert (sample["fit"] is None) == (sample["fit_state"] != "VALUE")
            assert sample["fit"] is None or 0 <= sample["fit"] <= 1
            assert bool(sample["evidence"]) == available
        assert "score" not in json.dumps(vessel)  # no ranking yet
    print(f"\n{folder.name}: {count} vessels, {len(reports)} reports, {elapsed:.2f} s")


def test_evidence_is_published_once_with_provenance(client, engine, root):
    ids, run_id = backtracked(client, engine, root, SOUND[2])
    correlate(engine, root, ids, run_id)
    summary = rows(engine, "SELECT summary, decision_state FROM runs WHERE id = :id",
                   id=run_id)[0]
    for name, item in summary[0]["correlation"]["artifacts"].items():
        data = next(root.rglob(f"{run_id}/{name}")).read_bytes()
        assert item["sha256"] == hashlib.sha256(data).hexdigest()
    assert summary[1] is None  # still no decision
    provenance = evidence(root, run_id)["provenance"]
    assert provenance["ais_assets"] and provenance["ais_rows_by_status"]["accepted"] > 0
    tracks = json.loads(next(root.rglob(f"{run_id}/tracks.geojson")).read_bytes())
    assert {f["properties"]["kind"] for f in tracks["features"]} == {
        "observed", "interpolation_supported"}
    with pytest.raises(Rejected, match="already"):
        correlate(engine, root, ids, run_id)
    assert rows(engine, "SELECT count(*) FROM candidates")[0][0] == 0


def test_correlation_guards(client, engine, root, monkeypatch):
    ids, run_id = backtracked(client, engine, root, SOUND[3])
    other = prepared(client)
    with pytest.raises(NotFound):
        correlate(engine, root, other, run_id)
    slices = next(root.rglob(f"{run_id}/origin_slices.nc"))
    original = slices.read_bytes()
    slices.write_bytes(original + b"\0")
    with pytest.raises(Rejected, match="checksum"):
        correlate(engine, root, ids, run_id)
    slices.write_bytes(original)
    monkeypatch.setattr(correlate_service, "AuditEvent",
                        lambda **values: AuditEvent(**{**values, "event_type": ""}))
    with pytest.raises(Exception, match="event_type"):
        correlate(engine, root, ids, run_id)
    assert not list(root.rglob("ais_evidence.json"))
    monkeypatch.undo()
    review(client, ids, "rejected")
    with pytest.raises(RunRefused):
        correlate(engine, root, ids, run_id)
    assert not list(root.rglob("ais_evidence.json"))
