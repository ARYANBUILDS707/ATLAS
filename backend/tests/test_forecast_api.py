"""Forward drift in a real job: available with enough forcing, explicitly unavailable without."""

import io
import json
import zipfile
from pathlib import Path

import pytest
from test_runs_api import (  # noqa: F401  (fixtures)
    SHORTLISTING, admit, client, database, engine, held, inputs, root, rows, settings, wait,
)

pytestmark = pytest.mark.integration

EXTENDED = (Path(__file__).parents[2] / "frontend/e2e/fixtures"
            / f"{SHORTLISTING.name}_synthetic_forcing_extended.nc")


def run_case(client, forcing: bytes | None = None):
    ids = inputs(client, SHORTLISTING)
    if forcing is not None:
        uploaded = client.post(
            f"/api/v1/cases/{ids['case']}/assets",
            params={"kind": "forcing_nc", "data_mode": "synthetic", "provider": "atlas-synthetic",
                    "product_id": "atlas-synthetic/forcing-extended/1", "license": "synthetic"},
            content=forcing, headers={"Content-Type": "application/x-netcdf"})
        assert uploaded.status_code == 201, uploaded.text
        ids["forcing"] = uploaded.json()
    accepted = admit(client, ids).json()
    job = wait(client, accepted["job_id"])
    assert job["state"] == "SUCCEEDED", job
    return ids, accepted["run_id"]


def test_short_forcing_leaves_the_investigation_intact(client):
    _, run_id = run_case(client)
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["decision"]["state"] == "AMBIGUOUS"

    body = client.get(f"/api/v1/runs/{run_id}/forecast").json()
    assert (body["status"], body["hours"], body["slices"]) == ("UNAVAILABLE", None, [])
    assert [a["hours"] for a in body["attempts"]] == [12, 6]
    assert {f["code"] for a in body["attempts"] for f in a["failures"]} == {"TIME_COVERAGE"}
    names = {a["name"] for a in run["artifacts"]}
    assert "forecast.json" in names and "forecast_slices.nc" not in names


def test_covering_forcing_gives_hourly_regions_without_changing_the_attribution(client):
    _, plain = run_case(client)
    _, run_id = run_case(client, EXTENDED.read_bytes())

    body = client.get(f"/api/v1/runs/{run_id}/forecast").json()
    assert (body["status"], body["hours"], body["kind"]) == (
        "AVAILABLE", 12, "retrospective_simulation")
    assert [s["hours_after"] for s in body["slices"]] == list(range(13))
    assert all(s["time"] >= body["observation_time"] for s in body["slices"])
    assert {f["properties"]["level"] for f in body["contours"]["features"]} == {0.5, 0.9}

    # The historical result does not depend on forcing after the observation.
    def scores(run):
        return [(c["vessel_id"], c["preliminary_score"], c["final_score"])
                for c in client.get(f"/api/v1/runs/{run}/candidates").json()["items"]]

    assert scores(run_id) == scores(plain)

    content = client.get(f"/api/v1/runs/{run_id}/package").content
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert {"forecast.json", "forecast_contours.geojson", "forecast_slices.nc"} <= set(
            archive.namelist())
        assert json.loads(archive.read("summary.json"))["forecast"]["status"] == "AVAILABLE"
    assert client.get(f"/api/v1/runs/{run_id}/integrity").json()["status"] == "VERIFIED"
