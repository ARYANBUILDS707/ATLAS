"""Evidence report and package: contents, verification, tampering and the download endpoints."""

import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from test_runs_api import (  # noqa: F401  (fixtures)
    SHORTLISTING, admit, client, database, engine, held, inputs, root, rows, settings, wait,
)

from atlas_api.reporting import verify

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def finished(databases, tmp_path_factory):
    """One real job, shared by the read-only checks below."""
    from alembic import command
    from fastapi.testclient import TestClient

    from atlas_api.config import get_settings
    from atlas_api.main import create_app

    name = databases.create()
    command.upgrade(databases.alembic(name), "head")
    folder = tmp_path_factory.mktemp("evidence")
    config = get_settings().model_copy(update={"postgres_db": name, "artifact_root": folder})
    with TestClient(create_app(config), raise_server_exceptions=False) as client:
        ids = inputs(client, SHORTLISTING)
        accepted = admit(client, ids).json()
        job = wait(client, accepted["job_id"])
        assert job["state"] == "SUCCEEDED", job
        yield client, ids, accepted["run_id"], folder


def get(finished, path):
    client, _, run_id, _ = finished
    return client.get(f"/api/v1/runs/{run_id}/{path}")


def files(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def rezip(contents: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in contents.items():
            archive.writestr(name, data)
    return out.getvalue()


def test_package_holds_the_export_set_and_identifies_its_run(finished):
    _, ids, run_id, _ = finished
    response = get(finished, "package")
    assert response.headers["content-type"] == "application/zip"
    contents = files(response.content)
    required = {"report.pdf", "slick.geojson", "contours.geojson", "origin_slices.nc",
                "tracks.geojson", "candidates.json", "summary.json", "config.json",
                "manifest.json", "forward_evidence.json", "forward_masks.nc", "particles.nc",
                "ais_evidence.json"}
    assert required <= set(contents)
    assert contents["slick.geojson"] == (SHORTLISTING / "slick.geojson").read_bytes()

    manifest = json.loads(contents["manifest.json"])
    assert (manifest["run_id"], manifest["case_id"]) == (run_id, ids["case"])
    assert manifest["methodology_id"] == "atlas-v3/config-1.2/rules-c18"
    assert manifest["validation"]["scientific_validation"] == "FAILED"
    assert manifest["data_modes"] == ["synthetic"]
    assert json.loads(contents["summary.json"])["preflight"]["passed"] is True
    assert {i["kind"] for i in manifest["inputs"]} == {"slick_geojson", "forcing_nc", "ais_csv"}
    assert "manifest.json" not in {f["name"] for f in manifest["files"]}
    if manifest["software"]["code_commit"].endswith("-dirty"):
        assert manifest["software"]["uncommitted_changes"] is True
    assert verify.verify_package(response.content) == []


def test_report_is_a_pdf_that_states_validation_and_limits(finished):
    report = get(finished, "report")
    assert report.headers["content-type"] == "application/pdf"
    assert report.content.startswith(b"%PDF-") and report.content.rstrip().endswith(b"%%EOF")
    assert len(report.content) > 100_000  # text plus the plots


def test_presentation_report_is_separate_labelled_and_leaves_the_evidence_verified(finished):
    client, ids, run_id, folder = finished
    assert get(finished, "presentation-report/info").json() == {"available": False}
    assert get(finished, "presentation-report").status_code == 404
    before = get(finished, "integrity").json()
    case_id = client.get(f"/api/v1/runs/{run_id}").json()["case_id"]
    folder_run = Path(folder) / "cases" / case_id / "runs" / run_id
    pdf = get(finished, "report").content  # any PDF bytes: only the storage contract is tested
    (folder_run / "presentation_report.pdf").write_bytes(pdf)
    (folder_run / "presentation_report.json").write_text(json.dumps({
        "sha256": hashlib.sha256(pdf).hexdigest(), "generated_at": "2026-01-01T00:00:00Z",
        "label": "Regenerated presentation report"}))
    info = get(finished, "presentation-report/info").json()
    assert info["available"] and info["bytes"] == len(pdf) and "Regenerated" in info["label"]
    download = get(finished, "presentation-report")
    assert download.content == pdf and download.headers["content-type"] == "application/pdf"
    assert get(finished, "report").content == pdf  # the run's own report is unchanged
    assert get(finished, "integrity").json() == before  # still VERIFIED, same files
    (folder_run / "presentation_report.pdf").write_bytes(pdf + b" ")  # tampering is refused
    assert get(finished, "presentation-report").status_code == 409
    (folder_run / "presentation_report.pdf").unlink()
    (folder_run / "presentation_report.json").unlink()


def test_manifest_and_integrity_endpoints(finished):
    manifest = get(finished, "manifest").content
    body = get(finished, "integrity").json()
    assert body["status"] == "VERIFIED" and body["problems"] == []
    assert body["manifest_sha256"] == hashlib.sha256(manifest).hexdigest()


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda c: c.pop("tracks.geojson"), "missing file: tracks.geojson"),
        (lambda c: c.update({"report.pdf": c["report.pdf"] + b" "}), "altered file: report.pdf"),
        (lambda c: c.update({"extra.txt": b"x"}), "file not listed in the manifest: extra.txt"),
        (lambda c: c.pop("manifest.json"), "manifest.json is missing"),
        (lambda c: c.update({"../escape": b"x"}), "unsafe file name"),
        (lambda c: c.update({"candidates.json": b'{"run_id":"x","case_id":"y"}'}),
         "candidates.json belongs to a different run or case"),
    ],
)
def test_tampering_is_detected(finished, change, expected):
    contents = files(get(finished, "package").content)
    change(contents)
    problems = verify.verify_package(rezip(contents))
    assert any(expected in p for p in problems), problems


def test_a_rewritten_manifest_needs_the_recorded_hash_to_be_detected(finished):
    contents = files(get(finished, "package").content)
    recorded = hashlib.sha256(contents["manifest.json"]).hexdigest()
    manifest = json.loads(contents["manifest.json"])
    contents["config.json"] = b"{}"
    for entry in manifest["files"]:
        if entry["name"] == "config.json":
            entry.update(sha256=hashlib.sha256(b"{}").hexdigest(), bytes=2)
    contents["manifest.json"] = json.dumps(manifest).encode()
    forged = rezip(contents)

    assert verify.verify_package(forged) == []
    assert "recorded at publication" in verify.verify_package(forged, recorded)[0]


def test_the_verifier_runs_on_its_own(finished, tmp_path):
    path = tmp_path / "package.zip"
    path.write_bytes(get(finished, "package").content)
    script = Path(verify.__file__)
    done = subprocess.run([sys.executable, "-I", str(script), str(path)], capture_output=True,
                          text=True, cwd=tmp_path, check=False)
    assert done.returncode == 0 and "VERIFIED" in done.stdout, done.stdout + done.stderr


def test_an_altered_stored_file_fails_the_integrity_check(finished):
    _, ids, run_id, folder = finished
    target = folder / "cases" / ids["case"] / "runs" / run_id / "tracks.geojson"
    original = target.read_bytes()
    target.write_bytes(original + b" ")
    try:
        body = get(finished, "integrity").json()
        assert body["status"] == "FAILED" and "tracks.geojson" in body["problems"][0]
    finally:
        target.write_bytes(original)


FALSE_LEAD = Path(__file__).resolve().parents[2] / "data/fixtures/dev/d6d66a840348"  # F03: source
# absent; this method is known to support a wrong vessel here


def test_a_supported_lead_is_presented_as_an_unverified_candidate_lead(databases, tmp_path):
    from alembic import command
    from atlas_science.presentation import LEAD_LABEL
    from fastapi.testclient import TestClient

    from atlas_api.config import get_settings
    from atlas_api.main import create_app

    name = databases.create()
    command.upgrade(databases.alembic(name), "head")
    config = get_settings().model_copy(update={"postgres_db": name, "artifact_root": tmp_path})
    with TestClient(create_app(config), raise_server_exceptions=False) as client:
        ids = inputs(client, FALSE_LEAD)
        accepted = admit(client, ids).json()
        assert wait(client, accepted["job_id"])["state"] == "SUCCEEDED"
        run = client.get(f"/api/v1/runs/{accepted['run_id']}").json()
        decision = client.get(f"/api/v1/runs/{accepted['run_id']}/decision").json()
        package = client.get(f"/api/v1/runs/{accepted['run_id']}/package").content
    if run["decision"]["state"] != "SUPPORTED_LEADS":
        pytest.skip(f"this run ended {run['decision']['state']}; no lead to present")
    for shown in (run["presentation"], decision["presentation"]):
        assert shown["decision_label"] == LEAD_LABEL == "UNVERIFIED CANDIDATE LEAD"
        assert shown["unverified_candidate_leads"] == run["supported"]
        assert "not an identification of a responsible vessel" in shown["notice"]
    summary = json.loads(files(package)["summary.json"])
    assert summary["decision"]["presentation"]["decision_label"] == LEAD_LABEL
    assert run["decision"]["state"] == "SUPPORTED_LEADS"  # the stored decision is unchanged
