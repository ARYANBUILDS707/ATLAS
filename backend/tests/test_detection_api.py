"""SAR upload, detection in a real worker, and the path into slick review. The raster is built here:
it is not SAR data and says nothing about detection accuracy."""

import json
import time
from pathlib import Path

import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from test_runs_api import database, engine, root, rows, settings  # noqa: F401  (fixtures)

pytestmark = pytest.mark.integration
OBSERVED = "2026-01-27T13:40:00Z"


@pytest.fixture
def client(settings, engine):  # noqa: F811
    from fastapi.testclient import TestClient

    from atlas_api.main import create_app

    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        yield client


def raster(dark=True) -> bytes:
    db = -14 + np.random.default_rng(5).normal(0, 0.8, (200, 200))
    y, x = np.mgrid[0:200, 0:200]
    if dark:
        db[((x - 100) / 25) ** 2 + ((y - 100) / 8) ** 2 <= 1] -= 8
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=200, height=200, count=1, dtype="float32",
                         crs="EPSG:32642", transform=from_origin(600_000, 1_450_000, 100, 100)
                         ) as data:
            data.write(db.astype("float32"), 1)
        return memory.read()


def new_case(client) -> str:
    return client.post("/api/v1/cases", json={
        "title": "SAR", "data_mode": "synthetic", "observation_time": OBSERVED,
        "horizon_hours": 12}).json()["id"]


def upload(client, case, content, **query):
    query = {"kind": "sar_geotiff", "data_mode": "synthetic", "provider": "test",
             "product_id": "built-in-test", "license": "none", **query}
    return client.post(f"/api/v1/cases/{case}/assets", params=query, content=content,
                       headers={"Content-Type": "image/tiff"})


def detect(client, case, asset, **values):
    body = {"sar_asset_id": asset, "units": "sigma0_db", "water": "all_water",
            "acquired_at": OBSERVED, **values}
    return client.post(f"/api/v1/cases/{case}/detections", json=body)


def finished(client, case, detection_id, seconds=60) -> dict:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        body = client.get(f"/api/v1/cases/{case}/detections/{detection_id}").json()
        if body["state"] != "RUNNING":
            return body
        time.sleep(0.1)
    raise AssertionError("detection did not finish")


def test_raster_to_candidate_to_reviewed_slick(client, engine, root):  # noqa: F811
    case = new_case(client)
    stored = upload(client, case, raster())
    assert stored.status_code == 201, stored.text
    asset = stored.json()
    assert asset["coverage"]["pixel_width_m"] == 100

    accepted = detect(client, case, asset["id"])
    assert accepted.status_code == 202
    body = finished(client, case, accepted.json()["detection_id"])
    assert body["state"] == "SUCCEEDED", body
    result = body["result"]
    assert result["method_id"] == "atlas-sar/dark-region-1"
    assert "not confirmed oil" in result["semantics"]
    [candidate] = result["candidates"]
    assert (root / "cases" / case / "detections" / body["detection_id"] / "mask.tif").is_file()
    # The same request is answered from the stored result.
    assert detect(client, case, asset["id"]).json() == body

    feature = {"type": "Feature", "geometry": candidate["geometry"], "properties": {
        "observed_at": OBSERVED, "source": "SAR candidate (not confirmed oil)"}}
    slick = client.post(
        f"/api/v1/cases/{case}/assets", params={"kind": "slick_geojson", "data_mode": "synthetic"},
        content=json.dumps(feature), headers={"Content-Type": "application/geo+json"})
    assert slick.status_code == 201, slick.text
    listed = client.get(f"/api/v1/cases/{case}/slicks").json()["items"]
    assert listed[0]["review_status"] == "pending"
    events = {row[0] for row in rows(
        engine, "SELECT event_type FROM audit_events WHERE case_id = :id", id=case)}
    assert {"sar_uploaded", "sar_detection_requested"} <= events


def test_refusals_and_a_failed_detection(client):
    case = new_case(client)
    assert upload(client, case, b"not a tiff").status_code == 422
    missing = client.post(f"/api/v1/cases/{case}/assets", content=raster(),
                          params={"kind": "sar_geotiff", "data_mode": "synthetic"},
                          headers={"Content-Type": "image/tiff"})
    assert missing.status_code == 422
    asset = upload(client, case, raster(dark=False)).json()["id"]
    assert detect(client, case, asset, acquired_at="2026-01-27T12:00:00Z").status_code == 422
    assert client.get(f"/api/v1/cases/{case}/detections/{'0' * 32}").status_code == 404
    assert client.get(f"/api/v1/cases/{case}/detections/nonsense").status_code == 404

    wrong = detect(client, case, asset, units="sigma0_linear").json()
    failed = finished(client, case, wrong["detection_id"])
    assert (failed["state"], failed["error_code"]) == ("FAILED", "UNITS_MISMATCH")

    empty = finished(client, case, detect(client, case, asset).json()["detection_id"])
    assert empty["state"] == "SUCCEEDED" and empty["result"]["candidates"] == []


# Pretrained model (M4.2), on the small REAL Sentinel-1 crop. Behaviour only, not accuracy.

REAL = Path(__file__).resolve().parents[2] / "data/sar/s1_mc20_20230924_vv_vh_384.tif"
BOTH = {"vv": 1, "vh": 2}


def model_installed(settings) -> bool:  # noqa: F811
    return settings.sar_model_path.is_file()


def real_case(client) -> tuple[str, str]:
    record = json.loads(REAL.with_suffix(".json").read_text())
    case = client.post("/api/v1/cases", json={
        "title": "Real SAR", "data_mode": "real", "observation_time": record["acquired_at"],
        "horizon_hours": 12}).json()["id"]
    stored = upload(client, case, REAL.read_bytes(), data_mode="real",
                    provider=record["provider"], product_id=record["product_id"],
                    license=record["license"])
    assert stored.status_code == 201, stored.text
    assert stored.json()["coverage"]["bands"] == 2
    return case, stored.json()["id"]


def test_detectors_are_listed_without_loading_the_model(client, settings):  # noqa: F811
    listed = {d["kind"]: d for d in client.get("/api/v1/detectors").json()}
    assert set(listed) == {"classical", "pretrained", "classical_x1", "physics"}
    physics = listed["physics"]
    assert (physics["default"], physics["experimental"], physics["available"]) == (False, True, True)
    assert physics["method_id"] == "atlas-sar/physics-1"
    assert "RETROSPECTIVE" in physics["evaluation_status"]
    assert any("not probabilities" in limit for limit in physics["limitations"])
    x1 = listed["classical_x1"]
    assert (x1["default"], x1["experimental"], x1["available"]) == (False, True, True)
    assert x1["method_id"] == "atlas-sar/dark-region-x1" and "held-out" in x1["evaluation_status"]
    pretrained = listed["pretrained"]
    assert pretrained["model"]["licence"] == "MIT"
    assert pretrained["model"]["classes_declared"] == ["sea", "look_alike", "mineral_oil"]
    assert pretrained["classes"] == ["not_oil", "oil"]
    assert any("look-alike" in limit for limit in pretrained["limitations"])
    assert pretrained["available"] is model_installed(settings)
    assert listed["classical"]["available"] is True
    assert (listed["classical"]["default"], listed["classical"]["experimental"]) == (True, False)
    assert (pretrained["default"], pretrained["experimental"]) == (False, True)
    assert any("Does not implement verified look-alike" in x for x in pretrained["limitations"])


def test_pretrained_requests_need_declared_vv_and_vh(client):
    case, asset = real_case(client)
    observed = json.loads(REAL.with_suffix(".json").read_text())["acquired_at"]
    for polarizations in (None, {"vv": 1}, {"vh": 2}):
        refused = detect(client, case, asset, acquired_at=observed, detector="pretrained",
                         polarizations=polarizations)
        assert refused.status_code == 422, polarizations
    assert detect(client, case, asset, acquired_at=observed, detector="pretrained",
                  polarizations={"vv": 1, "vh": 3}).status_code == 422


def test_real_scene_through_the_pretrained_model(client, root, settings):  # noqa: F811
    if not model_installed(settings):
        pytest.skip("run scripts/fetch_sar_model.py to install the model")
    case, asset = real_case(client)
    observed = json.loads(REAL.with_suffix(".json").read_text())["acquired_at"]
    accepted = detect(client, case, asset, acquired_at=observed, detector="pretrained",
                      polarizations=BOTH)
    assert accepted.status_code == 202, accepted.text
    body = finished(client, case, accepted.json()["detection_id"], seconds=300)
    assert body["state"] == "SUCCEEDED", body
    assert body["detector"] == "pretrained"
    result = body["result"]
    info = result["detector"]
    assert info["kind"] == "pretrained" and result["method_id"] == info["method_id"]
    assert info["model"]["sha256"] == "3cd5d7fdf973df7c547a5032bb02d625e40d93a6f7a77c4e0c536c288f3a112f"
    assert info["model"]["revision"].startswith("1e69cb7") and info["device"] == "cpu"
    assert info["runtime_s"] > 0 and info["tiles"] == 1
    assert result["polarizations"] == BOTH and result["band_descriptions"] == ["VV", "VH"]
    assert "not confirmed oil" in result["semantics"]
    assert info["experimental"] is True and info["inference"]["threads"] == 4
    assert info["inference"]["polarizations"] == BOTH and result["warnings"] == []
    folder = root / "cases" / case / "detections" / body["detection_id"]
    assert {p.name for p in folder.iterdir()} == {"mask.tif", "classes.tif", "overlay.png",
                                                 "result.json"}
    overlay = client.get(f"/api/v1/cases/{case}/detections/{body['detection_id']}/overlay.png")
    assert overlay.status_code == 200 and overlay.content[:4] == b"\x89PNG"
    assert len(body["overlay_bounds"]) == 4

    # The classical detector on the same raster is a different, separately named result.
    classical = finished(client, case, detect(
        client, case, asset, acquired_at=observed, polarizations=BOTH).json()["detection_id"])
    assert classical["state"] == "SUCCEEDED"
    assert classical["detection_id"] != body["detection_id"]
    assert classical["result"]["detector"]["kind"] == "classical"
    assert classical["result"]["detector"]["experimental"] is False
    # A request without `detector` runs the classical default.
    default = detect(client, case, asset, acquired_at=observed, polarizations=BOTH).json()
    assert default["detection_id"] == classical["detection_id"]

    # An AI candidate enters an investigation only as a slick awaiting analyst review; runs
    # refuse unreviewed slicks (test_runs_api).
    [candidate] = result["candidates"][:1]
    record = json.loads(REAL.with_suffix(".json").read_text())
    feature = {"type": "Feature", "geometry": candidate["geometry"], "properties": {
        "observed_at": observed, "source": "AI candidate (not confirmed oil)"}}
    slick = client.post(
        f"/api/v1/cases/{case}/assets", params={
            "kind": "slick_geojson", "data_mode": "real", "provider": record["provider"],
            "product_id": record["product_id"], "license": record["license"]},
        content=json.dumps(feature), headers={"Content-Type": "application/geo+json"})
    assert slick.status_code == 201, slick.text
    listed = client.get(f"/api/v1/cases/{case}/slicks").json()["items"]
    assert [s["review_status"] for s in listed] == ["pending"]


def test_a_missing_model_is_reported_never_replaced_by_classical(settings, engine, tmp_path):  # noqa: F811
    from fastapi.testclient import TestClient

    from atlas_api.main import create_app

    broken = settings.model_copy(update={"sar_model_path": tmp_path / "absent.pt"})
    with TestClient(create_app(broken), raise_server_exceptions=False) as client:
        listed = {d["kind"]: d for d in client.get("/api/v1/detectors").json()}
        assert listed["pretrained"]["available"] is False
        assert "not installed" in listed["pretrained"]["reason"]
        case, asset = real_case(client)
        observed = json.loads(REAL.with_suffix(".json").read_text())["acquired_at"]
        accepted = detect(client, case, asset, acquired_at=observed, detector="pretrained",
                          polarizations=BOTH)
        failed = finished(client, case, accepted.json()["detection_id"])
    assert failed["state"] == "FAILED" and failed["error_code"] == "MODEL_MISSING"
    assert failed["result"] is None


# Manual annotation support on the REAL crop: display, coverage check, review path.


def crop_polygon(fraction=0.25):
    """A square in the middle of the real crop, in WGS84 (UTM 16N -> lon/lat)."""
    import rasterio
    from pyproj import Transformer

    with rasterio.open(REAL) as data:
        (x0, y0, x1, y1), crs = data.bounds, data.crs
    cx, cy, half = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) * fraction / 2
    to = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    ring = [list(to.transform(x, y)) for x, y in ((cx - half, cy - half), (cx + half, cy - half),
                                                  (cx + half, cy + half), (cx - half, cy + half),
                                                  (cx - half, cy - half))]
    return {"type": "Polygon", "coordinates": [ring]}


def test_sar_display_image_and_coverage_for_annotation(client, root):
    case, asset = real_case(client)
    shown = client.get(f"/api/v1/cases/{case}/sar/{asset}/display").json()
    assert [b["description"] for b in shown["bands"]] == ["VV", "VH"]
    assert len(shown["corners"]) == 4 and shown["data_mode"] == "real"
    assert shown["bands"][1]["p98"] < shown["bands"][0]["p98"]
    for band, despeckle in ((1, 0), (2, 0), (1, 3)):
        image = client.get(f"/api/v1/cases/{case}/sar/{asset}/image.png",
                           params={"band": band, "despeckle": despeckle})
        assert image.status_code == 200 and image.content[:4] == b"\x89PNG"
    assert (root / "cases" / case / "sar" / asset / "display_b1_m3.png").is_file()
    assert client.get(f"/api/v1/cases/{case}/sar/{asset}/image.png",
                      params={"despeckle": 4}).status_code == 422
    assert client.get(f"/api/v1/cases/{case}/sar/{asset}/image.png",
                      params={"band": 3}).status_code == 422

    def coverage(geometry):
        return client.post(f"/api/v1/cases/{case}/sar/{asset}/coverage",
                           json={"geometry": geometry, "polarizations": BOTH})

    inside = coverage(crop_polygon()).json()
    assert inside["passed"] and inside["valid_fraction"] == 1.0 and inside["pixels"] > 1000
    too_big = coverage(crop_polygon(1.6)).json()
    assert not too_big["inside_raster"] and not too_big["passed"]
    assert coverage({"type": "Point", "coordinates": [-89, 29]}).status_code == 422


def test_a_manual_annotation_enters_only_as_a_pending_slick(client, engine):  # noqa: F811
    case, asset = real_case(client)
    observed = json.loads(REAL.with_suffix(".json").read_text())["acquired_at"]
    feature = {"type": "Feature", "geometry": crop_polygon(), "properties": {
        "observed_at": observed,
        "source": "MANUAL ANNOTATION by Test Analyst on SAR S1A_test (VV); not an AI detection",
        "annotation": {"method": "manual", "annotator": "Test Analyst", "sar_asset_id": asset,
                       "band": "VV", "display": {"despeckle_px": 3}}}}
    raw = json.dumps(feature).encode()
    slick = client.post(f"/api/v1/cases/{case}/assets", params={
        "kind": "slick_geojson", "data_mode": "real", "provider": "analyst", "product_id": "x",
        "license": "n/a"}, content=raw, headers={"Content-Type": "application/geo+json"})
    assert slick.status_code == 201, slick.text
    [stored] = client.get(f"/api/v1/cases/{case}/slicks").json()["items"]
    assert stored["review_status"] == "pending" and stored["source"].startswith("MANUAL")
    # The original bytes, with the annotation provenance, are what is stored and hashed.
    assert stored["sha256"] == __import__("hashlib").sha256(raw).hexdigest()
    events = {row[0] for row in rows(
        engine, "SELECT event_type FROM audit_events WHERE case_id = :id", id=case)}
    assert not any("review" in e and "accept" in e for e in events)


def test_experimental_multiscale_detector_is_named_and_never_the_default(client):
    case = new_case(client)
    asset = upload(client, case, raster()).json()
    default = finished(client, case, detect(client, case, asset["id"]).json()["detection_id"])
    assert default["result"]["method_id"] == "atlas-sar/dark-region-1"
    accepted = detect(client, case, asset["id"], detector="classical_x1")
    assert accepted.status_code == 202
    body = finished(client, case, accepted.json()["detection_id"])
    assert body["state"] == "SUCCEEDED", body
    assert body["detection_id"] != default["detection_id"]
    result = body["result"]
    assert result["method_id"] == "atlas-sar/dark-region-x1"
    assert result["detector"]["experimental"] is True
    assert "EXPERIMENTAL" in result["semantics"]
    assert result["detector"]["inference"]["candidate_diagnostics"]
    assert len(result["candidates"]) == 1


def test_physics_detector_exposes_quality_and_suitability_and_is_not_the_default(client):
    case = new_case(client)
    asset = upload(client, case, raster()).json()
    accepted = detect(client, case, asset["id"], detector="physics")
    assert accepted.status_code == 202
    body = finished(client, case, accepted.json()["detection_id"])
    assert body["state"] == "SUCCEEDED", body
    result = body["result"]
    assert result["method_id"] == "atlas-sar/physics-1"
    assert result["detector"]["experimental"] is True
    inference = result["detector"]["inference"]
    assert inference["validity"] == "per_channel (VV)" and inference["nesz"] is False
    assert inference["observation_suitability"]["scene_class"] == "NOT_ASSESSED"
    quality = inference["candidate_quality"]
    assert len(quality) == len(result["candidates"])
    assert all(q["tier"] in {"SUPPORTED", "WEAK", "UNSUPPORTED"} for q in quality)
    assert all(q["reliable_fraction"] is None for q in quality)  # no NESZ: not assessed
    default = finished(client, case, detect(client, case, asset["id"]).json()["detection_id"])
    assert default["result"]["method_id"] == "atlas-sar/dark-region-1"
