"""Job execution and the run API against real PostgreSQL, with development fixtures."""

import hashlib
import io
import json
import time
import uuid

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from test_ais_api import upload
from test_backtrack_service import review
from test_forcing_api import DEVELOPMENT, observable, prepared

from atlas_api.config import get_settings
from atlas_api.main import create_app
from atlas_api.services import worker

pytestmark = pytest.mark.integration

SOUND = [f for f in DEVELOPMENT if observable(f) == "none"]
BLOCKED = [f for f in DEVELOPMENT if observable(f) != "none"]
SHORTLISTING = next(f for f in SOUND if f.name == "3b6da7f53ef1")  # has candidates to test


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
def engine(databases, database):
    engine = create_engine(databases.url(database), poolclass=NullPool)
    yield engine
    with engine.begin() as connection:  # nothing may stay active for the next test
        connection.execute(text(
            "UPDATE jobs SET state = 'CANCELLED', finished_at = now()"
            " WHERE state IN ('QUEUED', 'RUNNING')"))
    engine.dispose()


@pytest.fixture
def client(settings, engine):
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def held(client, monkeypatch):
    """Admit jobs without dispatching them, so a test can run or cancel them itself."""
    monkeypatch.setattr(client.app.state.executor, "submit", lambda job_id: None)


def rows(engine, statement, **parameters):
    with engine.begin() as connection:
        result = connection.execute(text(statement), parameters)
        return result.fetchall() if result.returns_rows else []


def inputs(client, folder, ais=True, accept=True) -> dict:
    ids = prepared(client, folder)
    if ais:
        response = upload(client, ids["case"], (folder / "ais.csv").read_bytes()
                          if ais is True else ais)
        assert response.status_code == 201, response.text
    if accept:
        review(client, ids, "accepted")
    return ids


def body(ids, **values) -> dict:
    return {"slick_id": ids["slick"], "forcing_asset_id": ids["forcing"]["id"], "seed": 1,
            **values}


def admit(client, ids, **values):
    return client.post(f"/api/v1/cases/{ids['case']}/runs", json=body(ids, **values))


def wait(client, job_id, states=("SUCCEEDED", "FAILED", "CANCELLED"), seconds=90) -> dict:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] in states:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job stayed {job['state']}")


def cancel(client, job_id):
    return client.post(f"/api/v1/jobs/{job_id}/cancel", json={})


def error(response):
    return response.json()["error"]


def test_a_complete_investigation_through_the_api_and_a_real_worker(client, engine, root):
    ids = inputs(client, SHORTLISTING)
    response = admit(client, ids)
    assert response.status_code == 202, response.text
    accepted = response.json()
    run_id, job_id = accepted["run_id"], accepted["job_id"]
    assert client.get(f"/api/v1/jobs/{job_id}").json()["state"] in ("QUEUED", "RUNNING",
                                                                   "SUCCEEDED")
    job = wait(client, job_id)
    assert job["state"] == "SUCCEEDED", job
    assert job["started_at"] and job["finished_at"] and job["counters"]["particles"] == 1000

    base = f"/api/v1/runs/{run_id}"
    run = client.get(base).json()
    assert run["job"]["state"] == "SUCCEEDED"
    assert run["decision"]["state"] in ("AMBIGUOUS", "UNKNOWN_SOURCE", "SUPPORTED_LEADS")
    validation = run["validation"]
    if run["methodology_id"]:
        assert validation["scientific_validation"] == "FAILED"
    assert validation["mvp_acceptance"] == "NOT_MET"
    assert run["seed"] == 1 and len(run["input_hash"]) == 64 and run["code_commit"]

    slices = client.get(f"{base}/slices").json()["items"]
    assert len(slices) == 73 and slices == sorted(slices, key=lambda s: s["time"])
    latest = slices[-1]["time"]
    one = client.get(f"{base}/slices/{latest}").json()
    assert sum(f["properties"]["density"] for f in one["density"]["features"]) == (
        pytest.approx(1, abs=1e-3))
    assert {f["properties"]["level"] for f in one["regions"]["features"]} == {0.5, 0.9}
    assert one["vessels"] and {v["status"] for v in one["vessels"]} <= {
        "OBSERVED", "INTERPOLATED", "UNAVAILABLE"}
    assert all((v["lon"] is None) == (v["status"] == "UNAVAILABLE") for v in one["vessels"])
    assert client.get(f"{base}/slices/2000-01-01T00:00:00Z").status_code == 404
    assert client.get(f"{base}/contours", params={"time": latest}).json()["features"]

    tracks = client.get(f"{base}/tracks", params={"limit": 2}).json()
    assert tracks["total"] >= 2 and len({f["properties"]["vessel_id"]
                                         for f in tracks["features"]}) == 2

    candidates = client.get(f"{base}/candidates", params={"limit": 200}).json()
    assert candidates["total"] == len(candidates["items"]) > 0
    first = candidates["items"][0]
    detail = client.get(f"{base}/candidates/{first['id']}").json()
    assert detail["fit_series"] and detail["samples"]
    context = client.get(f"{base}/candidates/{first['id']}/behaviour").json()  # D127
    assert context["vessel_id"] == first["vessel_id"] and context["reports"] > 0
    assert context["method_id"] == "atlas-vessel-context/1"
    assert "Not evidence of a discharge" in context["semantics"]
    for item in candidates["items"]:  # untested stays null, never zero
        if item["selection"] != "SHORTLISTED":
            assert item["forward_median_iou"] is None and item["final_score"] is None

    forward = client.get(f"{base}/forward").json()
    sensitivity = client.get(f"{base}/sensitivity").json()
    assert "rank_flip" in sensitivity and sensitivity["preliminary"]
    if forward["available"]:
        assert forward["candidates"] and forward["observed_footprint"]["type"] == "Feature"
    decision = client.get(f"{base}/decision").json()
    assert decision["decision"] == run["decision"] and decision["unknown_source_possible"]
    assert "not a reliable identification" in decision["validation"]["supported_leads_label"]

    names = {a["name"] for a in run["artifacts"]}
    assert {"origin_slices.nc", "contours.geojson", "tracks.geojson", "summary.json"} <= names
    for artifact in run["artifacts"]:
        content = client.get(f"{base}/artifacts/{artifact['name']}")
        assert content.status_code == 200
        assert hashlib.sha256(content.content).hexdigest() == artifact["sha256"]
    for name in ("forcing.nc", "..%2F..%2Fsummary.json", ".env", "truth.json"):
        assert client.get(f"{base}/artifacts/{name}").status_code == 404

    listed = client.get(f"/api/v1/cases/{ids['case']}/runs").json()
    assert listed["total"] == 1 and listed["items"][0]["run_id"] == run_id
    assets = client.get(f"/api/v1/cases/{ids['case']}/assets").json()["items"]
    assert sorted(a["kind"] for a in assets) == ["ais_csv", "forcing_nc", "slick_geojson"]
    assert cancel(client, job_id).status_code == 409  # a finished job cannot be cancelled


@pytest.mark.parametrize("state", ["pending", "rejected"])
def test_an_unaccepted_slick_is_refused_and_audited(client, engine, state):
    ids = inputs(client, SOUND[0], accept=False)
    if state == "rejected":
        review(client, ids, "rejected")
    response = admit(client, ids)
    assert response.status_code == 409 and error(response)["code"] == "run_refused"
    assert error(response)["details"][0]["message"] == (
        "SLICK_NOT_REVIEWED" if state == "pending" else "SLICK_REJECTED")
    assert rows(engine, "SELECT count(*) FROM runs WHERE case_id = :id", id=ids["case"])[0][0] == 0
    assert rows(engine, "SELECT count(*) FROM audit_events WHERE case_id = :id"
                " AND event_type = 'run_refused'", id=ids["case"])[0][0] == 1


def test_missing_ais_is_refused_but_a_dataset_without_relevant_vessels_runs(client, engine, held,
                                                                           settings):
    ids = inputs(client, SOUND[0], ais=False)
    response = admit(client, ids)
    assert response.status_code == 409
    assert error(response)["details"][0]["message"] == "AIS_DATASET_MISSING"

    far = (b"vessel_id,timestamp,lon,lat,source_id\n"
           b"SYNFAR1,2026-01-01T00:00:00Z,-30.0,-40.0,test\n")
    assert upload(client, ids["case"], far).status_code == 201
    accepted = admit(client, ids)
    assert accepted.status_code == 202, accepted.text
    worker.execute_job(settings, uuid.UUID(accepted.json()["job_id"]))
    run = client.get(f"/api/v1/runs/{accepted.json()['run_id']}").json()
    assert run["job"]["state"] == "SUCCEEDED", run["job"]
    assert run["decision"]["state"] == "UNKNOWN_SOURCE"
    assert run["decision"]["reason_codes"] == ["NO_USABLE_CANDIDATE"]


def test_preflight_and_input_validation_refuse_the_run(client, engine):
    ids = inputs(client, BLOCKED[0])
    response = admit(client, ids)
    assert response.status_code == 422 and error(response)["code"] == "preflight_failed"
    assert error(response)["details"] and error(response)["details"][0]["field"]
    assert rows(engine, "SELECT count(*) FROM runs WHERE case_id = :id", id=ids["case"])[0][0] == 0
    assert rows(engine, "SELECT count(*) FROM audit_events WHERE case_id = :id"
                " AND event_type = 'run_refused'", id=ids["case"])[0][0] == 1

    good = inputs(client, SOUND[0])
    assert admit(client, good, horizon_hours=24).status_code == 422  # beyond the case horizon
    assert admit(client, good, seed=-1).status_code == 422
    assert admit(client, good, config={}).status_code == 422  # settings are not client input
    other = {**good, "slick": ids["slick"]}
    assert admit(client, other).status_code == 404  # another case's slick
    other = {**good, "forcing": ids["forcing"]}
    assert admit(client, other).status_code == 404


def test_a_queued_job_is_cancelled_and_never_executed(client, engine, held, settings):
    accepted = admit(client, inputs(client, SOUND[0])).json()
    run_id, job_id = accepted["run_id"], accepted["job_id"]
    response = client.get(f"/api/v1/runs/{run_id}/candidates")
    assert response.status_code == 409 and error(response)["code"] == "result_unavailable"
    assert client.post(f"/api/v1/jobs/{job_id}/cancel").status_code == 415
    assert cancel(client, job_id).json()["state"] == "CANCELLED"
    worker.execute_job(settings, uuid.UUID(job_id))
    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["state"] == "CANCELLED" and job["started_at"] is None
    assert rows(engine, "SELECT summary FROM runs WHERE id = :id", id=run_id)[0][0] is None


@pytest.mark.parametrize("stage", ["correlate_stored_run", "forward_stored_run"])
def test_a_cancelled_running_job_publishes_nothing_as_a_result(client, engine, held, settings,
                                                             monkeypatch, stage):
    accepted = admit(client, inputs(client, SHORTLISTING)).json()
    run_id, job_id = accepted["run_id"], accepted["job_id"]
    original = getattr(worker, stage)

    def cancel_during(*args, **kwargs):
        assert cancel(client, job_id).json()["cancel_requested"]
        return original(*args, **kwargs)

    monkeypatch.setattr(worker, stage, cancel_during)
    worker.execute_job(settings, uuid.UUID(job_id))
    assert client.get(f"/api/v1/jobs/{job_id}").json()["state"] == "CANCELLED"
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["decision"] is None and run["artifacts"] == [] and run["quality"] is None
    for path in ("decision", "candidates", "slices", "forward", "artifacts/summary.json"):
        assert client.get(f"/api/v1/runs/{run_id}/{path}").status_code == 409


def test_one_job_is_executed_once(client, engine, held, settings, monkeypatch):
    accepted = admit(client, inputs(client, SOUND[0])).json()
    job_id = uuid.UUID(accepted["job_id"])
    worker.execute_job(settings, job_id)
    finished = client.get(f"/api/v1/jobs/{job_id}").json()["finished_at"]
    calls = []
    monkeypatch.setattr(worker, "backtrack_stored_case", lambda *a, **k: calls.append(1))
    worker.execute_job(settings, job_id)
    assert not calls
    assert client.get(f"/api/v1/jobs/{job_id}").json()["finished_at"] == finished


def test_worker_failures_and_timeouts_are_recorded(client, engine, root, held, settings,
                                                  monkeypatch):
    ids = inputs(client, SOUND[1])
    first = admit(client, ids).json()
    forcing = root / rows(engine, "SELECT storage_key FROM assets WHERE id = :id",
                          id=ids["forcing"]["id"])[0][0]
    original = forcing.read_bytes()
    forcing.write_bytes(original + b" ")
    worker.execute_job(settings, uuid.UUID(first["job_id"]))
    job = client.get(f"/api/v1/jobs/{first['job_id']}").json()
    assert job["state"] == "FAILED" and job["error_code"] == "INPUT_INTEGRITY"
    forcing.write_bytes(original)

    second = admit(client, ids).json()

    def explode(*args, **kwargs):
        raise RuntimeError("internal detail that must not be exposed")

    monkeypatch.setattr(worker, "rank_stored_run", explode)
    worker.execute_job(settings, uuid.UUID(second["job_id"]))
    job = client.get(f"/api/v1/jobs/{second['job_id']}").json()
    assert job["state"] == "FAILED" and job["error_code"] == "INTERNAL_ERROR"
    assert "detail" not in (job["error_message"] or "")
    assert client.get(f"/api/v1/runs/{second['run_id']}/decision").status_code == 409
    monkeypatch.undo()

    third = admit(client, ids).json()
    worker.execute_job(settings.model_copy(update={"job_timeout_seconds": 0}),
                       uuid.UUID(third["job_id"]))
    job = client.get(f"/api/v1/jobs/{third['job_id']}").json()
    assert job["state"] == "FAILED" and job["error_code"] == "TIMEOUT"


def test_ais_uploaded_after_admission_fails_the_run(client, engine, held, settings):
    ids = inputs(client, SOUND[0])
    accepted = admit(client, ids).json()
    late = (b"vessel_id,timestamp,lon,lat,source_id\n"
            b"SYNLATE1,2026-01-01T00:00:00Z,10.0,10.0,test\n")
    assert upload(client, ids["case"], late).status_code == 201
    worker.execute_job(settings, uuid.UUID(accepted["job_id"]))
    job = client.get(f"/api/v1/jobs/{accepted['job_id']}").json()
    assert job["state"] == "FAILED" and job["error_code"] == "INPUT_CHANGED"


def test_the_queue_is_bounded(settings, engine, monkeypatch):
    small = settings.model_copy(update={"max_active_jobs": 1})
    with TestClient(create_app(small), raise_server_exceptions=False) as client:
        monkeypatch.setattr(client.app.state.executor, "submit", lambda job_id: None)
        ids = inputs(client, SOUND[0])
        assert admit(client, ids).status_code == 202
        response = admit(client, ids)
        assert response.status_code == 429 and error(response)["code"] == "queue_full"


def test_interrupted_jobs_are_failed_on_startup(settings, engine):
    with TestClient(create_app(settings)) as client:
        client.app.state.executor.submit = lambda job_id: None
        ids = inputs(client, SOUND[0])
        running, queued = admit(client, ids).json(), admit(client, ids).json()
        rows(engine, "UPDATE jobs SET state = 'RUNNING', started_at = now() WHERE id = :id",
             id=running["job_id"])
    with TestClient(create_app(settings)) as client:
        for job_id in (running["job_id"], queued["job_id"]):
            job = client.get(f"/api/v1/jobs/{job_id}").json()
            assert job["state"] == "FAILED" and job["error_code"] == "INTERRUPTED"
            assert job["finished_at"]


def test_a_crashed_worker_fails_its_job_and_the_pool_recovers(settings, engine):
    single = settings.model_copy(update={"job_workers": 1})
    with TestClient(create_app(single), raise_server_exceptions=False) as client:
        ids = inputs(client, SOUND[0])
        first = admit(client, ids).json()
        wait(client, first["job_id"], states=("RUNNING",))
        waiting = admit(client, ids).json()
        for process in list(client.app.state.executor.processes()):
            process.kill()
        job = wait(client, first["job_id"])
        assert job["state"] == "FAILED" and job["error_code"] == "WORKER_CRASHED"
        assert wait(client, waiting["job_id"])["state"] == "SUCCEEDED"
