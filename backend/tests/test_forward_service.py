"""The complete inference path against real PostgreSQL, with development fixtures."""

import hashlib
import io
import json
import time
import uuid

import pytest
import xarray as xr
from alembic import command
from atlas_science.config import ScientificConfig
from atlas_science.validation import METHODOLOGY_ID
from conftest import CONFIG
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from test_ais_api import upload
from test_backtrack_service import review
from test_forcing_api import DEVELOPMENT, observable, prepared

from atlas_api.config import get_settings
from atlas_api.errors import Rejected
from atlas_api.main import create_app
from atlas_api.models import AuditEvent
from atlas_api.services import forward as forward_service
from atlas_api.services.correlate import correlate_stored_run
from atlas_api.services.eligibility import RunRefused
from atlas_api.services.inference import run_inference
from atlas_api.services.rank import rank_stored_run
from atlas_api.storage import LocalArtifactStore

pytestmark = pytest.mark.integration

SOUND = [f for f in DEVELOPMENT if observable(f) == "none"]
NEW = {"forward_evidence.json", "forward_masks.nc", "final_ranking.json", "final_manifest.json"}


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


def inputs(client, folder) -> dict:
    ids = prepared(client, folder)
    response = upload(client, ids["case"], (folder / "ais.csv").read_bytes())
    assert response.status_code == 201, response.text
    review(client, ids, "accepted")
    return ids


def infer(engine, root, ids, seed=1):
    return run_inference(
        engine, LocalArtifactStore(root), uuid.UUID(ids["case"]), uuid.UUID(ids["slick"]),
        uuid.UUID(ids["forcing"]["id"]), ScientificConfig.model_validate(CONFIG), seed)


def ranked(client, engine, root, folder):
    """Stop after the preliminary ranking."""
    from test_backtrack_service import call

    ids = inputs(client, folder)
    run_id = call(engine, root, ids)
    store, case_id = LocalArtifactStore(root), uuid.UUID(ids["case"])
    correlate_stored_run(engine, store, case_id, run_id)
    rank_stored_run(engine, store, case_id, run_id)
    return ids, run_id


def forward(engine, root, ids, run_id):
    return forward_service.forward_stored_run(
        engine, LocalArtifactStore(root), uuid.UUID(ids["case"]), run_id)


def files(root, run_id) -> dict:
    return {p.name: p for p in root.rglob(f"{run_id}/*") if p.is_file()}


@pytest.mark.parametrize("folder", DEVELOPMENT, ids=lambda f: f.name)
def test_complete_inference_on_every_development_fixture(client, engine, root, folder):
    ids = inputs(client, folder)
    started = time.perf_counter()
    result = infer(engine, root, ids)
    elapsed = time.perf_counter() - started
    if observable(folder) != "none":
        assert result.run_id is None and result.decision.state == "BLOCKED"
        assert result.preflight_failures
        assert rows(engine, "SELECT count(*) FROM runs WHERE case_id = :id",
                    id=ids["case"])[0][0] == 0
        print(f"\n{folder.name}: BLOCKED {list(result.preflight_failures)}")
        return

    run = rows(engine, "SELECT decision_state, reason_codes, decided_at, summary FROM runs"
               " WHERE id = :id", id=result.run_id)[0]
    assert run.decision_state == result.decision.state.value and run.decided_at
    candidates = rows(engine, "SELECT vessel_id, preliminary_score, forward_median_iou,"
                      " final_score, forward_metrics FROM candidates WHERE run_id = :id",
                      id=result.run_id)
    shortlist = run.summary["ranking"]["shortlist"]
    for row in candidates:
        if row.vessel_id not in shortlist:  # untested stays null, never zero
            assert (row.forward_median_iou, row.final_score, row.forward_metrics) == (None,) * 3
        if row.final_score is not None:
            assert row.final_score == pytest.approx(
                0.6 * row.preliminary_score + 0.4 * row.forward_median_iou)
    if result.decision.state == "SUPPORTED_LEADS":
        assert run.summary["forward"]["supported"]
        assert not run.summary["ranking"]["eligibility_instability"]
        assert not run.summary["ranking"]["rank_flip"]

    published = files(root, result.run_id)
    if "forward" in run.summary:
        assert NEW <= set(published)
        manifest = json.loads(published["final_manifest.json"].read_bytes())["files"]
        assert {item["name"] for item in manifest} == set(published) - {"final_manifest.json"}
        for item in manifest:
            data = published[item["name"]].read_bytes()
            assert item["sha256"] == hashlib.sha256(data).hexdigest()
        evidence = json.loads(published["forward_evidence.json"].read_bytes())
        masks = xr.open_dataset(
            io.BytesIO(published["forward_masks.nc"].read_bytes()), engine="scipy").load()
        assert int(masks.observed.sum()) == evidence["observed_cells"]
        # Runs name their methodology; its validation status is looked up, never stored (Q15).
        final = json.loads(published["final_ranking.json"].read_bytes())
        assert {run.summary["forward"]["methodology_id"], evidence["methodology_id"],
                final["methodology_id"]} == {METHODOLOGY_ID}
        assert "scientific_validation" not in final | run.summary["forward"]
        for candidate in evidence["candidates"]:
            assert candidate["scheduled"] == len(candidate["hypotheses"]) in (0, 2, 4)
            assert candidate["valid"] + candidate["invalid"] + candidate["unavailable"] == (
                candidate["scheduled"])
            assert all(h["particles"] in (0, 200) for h in candidate["hypotheses"])
    size = sum(p.stat().st_size for p in published.values())
    print(f"\n{folder.name}: {run.decision_state} {run.reason_codes} {elapsed:.1f} s "
          f"{size / 1e6:.1f} MB")


def test_published_results_cannot_change_or_be_recomputed(client, engine, root):
    ids, run_id = ranked(client, engine, root, SOUND[1])
    before = {name: path.read_bytes() for name, path in files(root, run_id).items()}
    decision = forward(engine, root, ids, run_id)
    for name, data in before.items():  # earlier artifacts are untouched
        assert files(root, run_id)[name].read_bytes() == data
    with pytest.raises(Rejected, match="already"):
        forward(engine, root, ids, run_id)
    other = "AMBIGUOUS" if decision["state"] != "AMBIGUOUS" else "UNKNOWN_SOURCE"
    with pytest.raises(DBAPIError, match="published decision"):
        rows(engine, f"UPDATE runs SET decision_state = '{other}' WHERE id = :id", id=run_id)


def test_the_same_inputs_give_the_same_forward_artifacts(client, engine, root):
    results = []
    for _ in range(2):
        ids = inputs(client, SOUND[2])
        run_id = infer(engine, root, ids, seed=5).run_id
        published = files(root, run_id)
        data = json.loads(published["final_ranking.json"].read_bytes())
        data.pop("provenance")
        evidence = json.loads(published["forward_evidence.json"].read_bytes())["candidates"]
        results.append((data["candidates"], data["decision"],
                        [[h["iou"] for h in c["hypotheses"]] for c in evidence]))
    assert results[0] == results[1]


def test_failures_publish_nothing(client, engine, root, monkeypatch):
    ids, run_id = ranked(client, engine, root, SOUND[3])
    path = files(root, run_id)["ranking.json"]
    original = path.read_bytes()
    path.write_bytes(original + b" ")
    with pytest.raises(Rejected, match="checksum"):
        forward(engine, root, ids, run_id)
    path.write_bytes(original)
    monkeypatch.setattr(forward_service, "AuditEvent",
                        lambda **values: AuditEvent(**{**values, "event_type": ""}))
    with pytest.raises(DBAPIError):
        forward(engine, root, ids, run_id)
    assert not NEW & set(files(root, run_id))
    state = rows(engine, "SELECT decision_state, summary FROM runs WHERE id = :id", id=run_id)[0]
    assert state.decision_state is None and "forward" not in state.summary
    assert rows(engine, "SELECT count(*) FROM candidates WHERE run_id = :id"
                " AND forward_median_iou IS NOT NULL", id=run_id)[0][0] == 0
    monkeypatch.undo()
    review(client, ids, "rejected")
    with pytest.raises(RunRefused):
        forward(engine, root, ids, run_id)
    with pytest.raises(RunRefused):
        infer(engine, root, ids)
