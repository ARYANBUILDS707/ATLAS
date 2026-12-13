"""Preliminary ranking of stored runs against real PostgreSQL, with development fixtures."""

import hashlib
import json
import uuid

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from test_ais_api import SOUND, backtracked, correlate, upload
from test_backtrack_service import call, review
from test_forcing_api import prepared

from atlas_api.config import get_settings
from atlas_api.errors import NotFound, Rejected
from atlas_api.main import create_app
from atlas_api.models import AuditEvent
from atlas_api.services import rank as rank_service
from atlas_api.services.eligibility import RunRefused
from atlas_api.storage import LocalArtifactStore

pytestmark = pytest.mark.integration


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
        result = connection.execute(text(statement), parameters)
        return result.fetchall() if result.returns_rows else []


def rank(engine, root, ids, run_id):
    return rank_service.rank_stored_run(
        engine, LocalArtifactStore(root), uuid.UUID(ids["case"]), run_id)


def evaluated(client, engine, root, folder):
    ids, run_id = backtracked(client, engine, root, folder)
    correlate(engine, root, ids, run_id)
    return ids, run_id, rank(engine, root, ids, run_id)


def document(root, run_id) -> dict:
    return json.loads(next(root.rglob(f"{run_id}/ranking.json")).read_bytes())


@pytest.mark.parametrize("folder", SOUND, ids=lambda f: f.name)
def test_development_fixture_is_ranked_without_a_supported_lead(client, engine, root, folder):
    ids, run_id, status = evaluated(client, engine, root, folder)
    result = document(root, run_id)
    candidates = rows(engine, "SELECT vessel_id, peak_fit, support_fit, preliminary_score,"
                      " forward_median_iou, final_score, forward_metrics, evidence FROM candidates"
                      " WHERE run_id = :id", id=run_id)
    assert len(candidates) == len(result["preliminary"]["scores"]) > 0
    for row in candidates:
        assert (row.forward_median_iou, row.final_score, row.forward_metrics) == (None,) * 3
        if row.preliminary_score is not None:
            assert row.preliminary_score == pytest.approx(
                0.75 * row.peak_fit + 0.25 * row.support_fit)
        excluded = row.evidence["selection"] == "EXCLUDED"
        assert bool(row.evidence["exclusions"]) or not excluded
    shortlist = result["preliminary"]["shortlist"]
    assert len(shortlist) <= 5
    changes = [v["change"] for v in result["preliminary"]["variants"]]
    quality = rows(engine, "SELECT quality FROM runs WHERE id = :id", id=run_id)[0][0]
    assert quality["rank_flip"] == ("RANK_FLIP" in changes) == result["preliminary"]["rank_flip"]
    assert quality["eligibility_instability"] == ("ELIGIBILITY_INSTABILITY" in changes)
    assert "normal" in quality  # the backtrack slice counts are kept
    state = rows(engine, "SELECT decision_state, reason_codes FROM runs WHERE id = :id",
                 id=run_id)[0]
    if status == "AWAITING_FORWARD_TEST":
        assert tuple(state) == (None, []) and result["decision"] is None
    else:
        assert state.decision_state == "UNKNOWN_SOURCE" and state.reason_codes
    assert state.decision_state != "SUPPORTED_LEADS"
    print(f"\n{folder.name}: {status.value} shortlist={len(shortlist)} "
          f"untested={len(result['preliminary']['plausible_untested'])} "
          f"flip={result['preliminary']['rank_flip']} candidates={len(candidates)}")


def test_artifact_is_hashed_repeatable_and_ranked_once(client, engine, root):
    ids, run_id, _ = evaluated(client, engine, root, SOUND[1])
    data = next(root.rglob(f"{run_id}/ranking.json")).read_bytes()
    summary = rows(engine, "SELECT summary FROM runs WHERE id = :id", id=run_id)[0][0]
    assert summary["ranking"]["artifacts"]["ranking.json"]["sha256"] == hashlib.sha256(
        data).hexdigest()
    result = document(root, run_id)
    assert result["tolerance_radius_m"] == 1000 and result["gates"]["min_support_bins"] == 2
    assert result["sensitivity"]["tolerance_radii_m"] == [500, 1000, 2000]
    assert set(result["provenance"]["input_sha256"]) == {"origin_slices.nc", "ais_evidence.json"}
    with pytest.raises(Rejected, match="already ranked"):
        rank(engine, root, ids, run_id)


def test_determined_abstention_is_published_and_immutable(client, engine, root):
    """One vessel far from the origin: nothing for forward testing to examine."""
    ids = prepared(client)
    case = json.loads((SOUND[0].parent / SOUND[0].name / "case.json").read_bytes())
    far = ("vessel_id,timestamp,lon,lat,source_id\n"
           f"FAR,{case['observation_time']},10.0,10.0,s\n")
    assert upload(client, ids["case"], far.encode()).status_code == 201
    review(client, ids, "accepted")
    run_id = call(engine, root, ids)
    correlate(engine, root, ids, run_id)
    assert rank(engine, root, ids, run_id) == "NO_ELIGIBLE_CANDIDATE"
    state = rows(engine, "SELECT decision_state, reason_codes, decided_at FROM runs"
                 " WHERE id = :id", id=run_id)[0]
    assert state.decision_state == "UNKNOWN_SOURCE" and state.decided_at
    assert state.reason_codes == ["NO_USABLE_CANDIDATE"]
    assert document(root, run_id)["decision"]["state"] == "UNKNOWN_SOURCE"
    for change in ("decision_state = 'SUPPORTED_LEADS'", "reason_codes = '[\"RANK_FLIP\"]'",
                   "decided_at = now()",
                   "decision_state = NULL, decided_at = NULL, reason_codes = '[]'"):
        with pytest.raises(DBAPIError, match="published decision"):
            rows(engine, f"UPDATE runs SET {change} WHERE id = :id", id=run_id)
    rows(engine, "UPDATE runs SET summary = summary WHERE id = :id", id=run_id)  # still allowed
    events = rows(engine, "SELECT event_type FROM audit_events WHERE run_id = :id", id=run_id)
    assert "decision_published" in [e[0] for e in events]


def test_guards_and_atomicity(client, engine, root, monkeypatch):
    ids, run_id = backtracked(client, engine, root, SOUND[2])
    with pytest.raises(Rejected, match="AIS evidence is required"):
        rank(engine, root, ids, run_id)
    correlate(engine, root, ids, run_id)
    with pytest.raises(NotFound):
        rank(engine, root, prepared(client), run_id)
    path = next(root.rglob(f"{run_id}/ais_evidence.json"))
    original = path.read_bytes()
    path.write_bytes(original + b" ")
    with pytest.raises(Rejected, match="checksum"):
        rank(engine, root, ids, run_id)
    path.write_bytes(original)
    monkeypatch.setattr(rank_service, "AuditEvent",
                        lambda **values: AuditEvent(**{**values, "event_type": ""}))
    with pytest.raises(DBAPIError):
        rank(engine, root, ids, run_id)
    assert not list(root.rglob("ranking.json"))
    assert rows(engine, "SELECT count(*) FROM candidates WHERE run_id = :id", id=run_id)[0][0] == 0
    monkeypatch.undo()
    review(client, ids, "rejected")
    with pytest.raises(RunRefused):
        rank(engine, root, ids, run_id)
    assert not list(root.rglob("ranking.json"))
