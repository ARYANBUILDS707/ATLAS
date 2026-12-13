"""Forcing intake and preflight against real PostgreSQL, using development fixtures only."""

import copy
import hashlib
import json
import time
import uuid
from datetime import datetime

import pytest
import xarray as xr
from alembic import command
from conftest import CONFIG
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from atlas_api.api.v1 import assets
from atlas_api.config import REPO_ROOT, get_settings
from atlas_api.main import create_app
from atlas_api.models import AuditEvent
from atlas_api.services import forcing as forcing_service

pytestmark = pytest.mark.integration

DEVELOPMENT = sorted((REPO_ROOT / "data" / "fixtures" / "dev").glob("*"))
NETCDF = {"Content-Type": "application/x-netcdf"}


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
def sql(databases, database):
    engine = create_engine(databases.url(database), poolclass=NullPool)

    def run(statement, **parameters):
        with engine.begin() as connection:
            result = connection.execute(text(statement), parameters)
            return result.fetchall() if result.returns_rows else []

    yield run
    engine.dispose()


def read(folder, name) -> bytes:
    return (folder / name).read_bytes()


def observable(folder) -> str:
    """What is visibly wrong with a fixture's forcing, judged from the input alone."""
    case = json.loads(read(folder, "case.json"))
    with xr.open_dataset(folder / "forcing.nc", engine="scipy") as data:
        first = data.time.values[0].astype("datetime64[s]").astype(float)
        observed = datetime.fromisoformat(case["observation_time"]).timestamp()
        if bool((data.valid_mask == 0).any()):
            return "MISSING_DATA"
        if data.sizes["lon"] < 10:
            return "SPATIAL_COVERAGE"
        if first > observed - case["horizon_hours"] * 3600:
            return "TIME_COVERAGE"
    return "none"


SOUND = next(f for f in DEVELOPMENT if observable(f) == "none")


def new_case(client, folder=SOUND) -> str:
    case = json.loads(read(folder, "case.json"))
    response = client.post("/api/v1/cases", json={
        "title": "t", "data_mode": "synthetic", "observation_time": case["observation_time"],
        "horizon_hours": case["horizon_hours"]})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def upload_forcing(client, case_id, body, headers=NETCDF, **params):
    params = {"kind": "forcing_nc", "data_mode": "synthetic", "provider": "atlas-synthetic",
              "product_id": "atlas-synthetic/forcing.nc/1", "license": "synthetic", **params}
    params = {key: value for key, value in params.items() if value is not None}
    return client.post(f"/api/v1/cases/{case_id}/assets", params=params, content=body,
                       headers=headers)


def prepared(client, folder=SOUND) -> dict:
    case_id = new_case(client, folder)
    slick = client.post(f"/api/v1/cases/{case_id}/assets",
                        params={"kind": "slick_geojson", "data_mode": "synthetic"},
                        content=read(folder, "slick.geojson"),
                        headers={"Content-Type": "application/geo+json"})
    forcing = upload_forcing(client, case_id, read(folder, "forcing.nc"))
    assert slick.status_code == forcing.status_code == 201, forcing.text
    return {"case": case_id, "slick": slick.json()["id"], "forcing": forcing.json()}


def check(client, ids, **transport):
    config = copy.deepcopy(CONFIG)
    config["transport"].update(transport)
    return client.post(f"/api/v1/cases/{ids['case']}/preflight", json={
        "slick_id": ids["slick"], "forcing_asset_id": ids["forcing"]["id"], "config": config})


def files(root) -> list:
    return [p for p in root.rglob("*.nc") if p.is_file()]


def test_forcing_is_persisted_with_checksum_coverage_and_audit(client, root, sql):
    body = read(SOUND, "forcing.nc")
    case_id = new_case(client)
    listed = json.loads(read(SOUND, "manifest.json"))["files"]
    digest = next(item["sha256"] for item in listed if item["name"] == "forcing.nc")
    response = upload_forcing(client, case_id, body, sha256=digest)
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset["sha256"] == digest == hashlib.sha256(body).hexdigest()
    assert asset["size_bytes"] == len(body) and files(root)[0].read_bytes() == body
    coverage = asset["coverage"]
    assert coverage["native_cadence_s"] == 3600 and coverage["includes_tides"] is True
    assert coverage["grid_spacing_lat_deg"] == pytest.approx(0.1)
    row = sql("SELECT kind, provider, product_id, license, coverage->>'native_cadence_s'"
              " FROM assets WHERE id = :id", id=asset["id"])[0]
    assert tuple(row)[:4] == ("forcing_nc", "atlas-synthetic", "atlas-synthetic/forcing.nc/1",
                              "synthetic")
    events = sql("SELECT event_type FROM audit_events WHERE case_id = :id ORDER BY created_at",
                 id=case_id)
    assert [e[0] for e in events] == ["case_created", "forcing_uploaded"]
    assert upload_forcing(client, case_id, body).status_code == 409 and len(files(root)) == 1


def modified(change) -> bytes:
    with xr.open_dataset(SOUND / "forcing.nc", engine="scipy", decode_times=False) as data:
        data = data.load()
    change(data)
    return bytes(data.to_netcdf(engine="scipy", format="NETCDF3_64BIT"))


@pytest.mark.parametrize(
    ("status", "body", "params"),
    [
        (422, b"not netcdf", {}),
        (422, modified(lambda d: d.u_wind.attrs.update(units="knots")), {}),
        (422, None, {"provider": None}),
        (422, None, {"license": None}),
        (422, None, {"data_mode": "real"}),
        (422, None, {"sha256": "0" * 64}),
        (415, None, {"headers": {"Content-Type": "application/octet-stream"}}),
    ],
)
def test_rejected_forcing_stores_nothing(client, root, sql, status, body, params):
    case_id = new_case(client)
    body = read(SOUND, "forcing.nc") if body is None else body
    response = upload_forcing(client, case_id, body, **params)
    assert response.status_code == status, response.text
    assert files(root) == []
    assert sql("SELECT count(*) FROM assets WHERE case_id = :id", id=case_id)[0][0] == 0


def test_size_limit(client, root, monkeypatch):
    monkeypatch.setitem(assets.UPLOADS, "forcing_nc", (("application/x-netcdf",), 1000))
    response = upload_forcing(client, new_case(client), read(SOUND, "forcing.nc"))
    assert response.status_code == 413 and files(root) == []


def test_failed_database_write_removes_the_file(client, root, monkeypatch):
    monkeypatch.setattr(forcing_service, "AuditEvent",
                        lambda **values: AuditEvent(**{**values, "event_type": ""}))
    assert upload_forcing(client, new_case(client), read(SOUND, "forcing.nc")).status_code == 409
    assert files(root) == []


@pytest.mark.parametrize("folder", DEVELOPMENT, ids=lambda f: f.name)
def test_preflight_on_every_development_fixture(client, folder, sql):
    ids = prepared(client, folder)
    started = time.perf_counter()
    response = check(client, ids)
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    report = response.json()["report"]
    codes = {finding["code"] for finding in report["failures"]}
    expected = observable(folder)
    if expected == "none":
        assert report["passed"] and not codes, report["failures"]
    else:
        assert not report["passed"] and expected in codes, report["failures"]
    assert response.json()["slick_review_status"] == "pending"
    assert elapsed < 10
    audit = sql("SELECT event_type, details FROM audit_events WHERE case_id = :id"
                " AND event_type LIKE 'preflight%'", id=ids["case"])
    assert audit[0][0] == ("preflight_passed" if report["passed"] else "preflight_failed")
    assert set(audit[0][1]["failures"]) == codes
    for table in ("runs", "jobs"):
        assert sql(f"SELECT count(*) FROM {table}")[0][0] == 0


def test_development_fixtures_include_each_damage_mode():
    kinds = [observable(f) for f in DEVELOPMENT]
    assert sorted(set(kinds) - {"none"}) == ["MISSING_DATA", "SPATIAL_COVERAGE", "TIME_COVERAGE"]
    assert kinds.count("none") == 9


def test_reduced_horizon_is_a_new_explicit_request(client):
    short = next(f for f in DEVELOPMENT if observable(f) == "TIME_COVERAGE")
    ids = prepared(client, short)
    assert not check(client, ids).json()["report"]["passed"]
    reduced = check(client, ids, horizon_hours=3).json()
    assert reduced["report"]["passed"] and reduced["report"]["horizon_hours"] == 3
    assert reduced["config_hash"] != check(client, ids).json()["config_hash"]
    assert check(client, ids, horizon_hours=24).status_code == 422  # beyond the case horizon


def test_preflight_cannot_mix_cases(client):
    first, second = prepared(client), prepared(client)
    for key, value in (("slick", second["slick"]), ("forcing", second["forcing"])):
        assert check(client, {**first, key: value}).status_code == 404
    assert check(client, {**first, "case": str(uuid.uuid4())}).status_code == 404


def test_altered_stored_file_is_not_used(client, root):
    ids = prepared(client)
    path = files(root)[0]
    path.write_bytes(path.read_bytes() + b"\0")
    response = check(client, ids)
    assert response.status_code == 409 and "checksum" in response.json()["error"]["message"]
