"""Pretrained SAR model: safe loading, preprocessing, tiling, real-data inference, georeferencing.

The real-data checks use a 384 x 384 crop of one Sentinel-1 scene (REAL data, no labels). They show
that inference runs and is placed correctly; they say nothing about accuracy.
"""

import json
import pickle
from pathlib import Path

import numpy as np
import pytest
import rasterio
from shapely.geometry import box, shape

from atlas_science import sar_model
from atlas_science.sar import Polarizations, SarError, read

torch = pytest.importorskip("torch", reason="install the ml extra: uv sync --extra ml")

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "models/tidetrace-oil-unet" / sar_model.CARD.revision / sar_model.CARD.file
REAL = ROOT / "data/sar/s1_mc20_20230924_vv_vh_384.tif"
needs_model = pytest.mark.skipif(not MODEL.is_file(),
                                 reason="run scripts/fetch_sar_model.py to install the model")
BOTH = Polarizations(vv=1, vh=2)


@pytest.fixture(scope="module")
def loaded():
    if not MODEL.is_file():
        pytest.skip("run scripts/fetch_sar_model.py to install the model")
    return sar_model.load(MODEL)


def pinned_to(monkeypatch, path: Path) -> None:
    """Make an arbitrary file the 'pinned' one, to reach the checks after the hash."""
    card = sar_model.CARD.model_copy(update={"sha256": sar_model.sha256_file(path),
                                             "size_bytes": path.stat().st_size})
    monkeypatch.setattr(sar_model, "CARD", card)


@needs_model
def test_pinned_checkpoint_loads_strictly_with_weights_only(loaded):
    assert sar_model.sha256_file(MODEL) == sar_model.CARD.sha256
    assert loaded.device == "cpu"
    assert (loaded.mean_db, loaded.std_db) == pytest.approx((-20.8512, 9.3930), abs=1e-4)
    blob = torch.load(MODEL, map_location="cpu", weights_only=True)
    assert set(blob) == {"state_dict", "meta", "metrics"}
    assert {k: blob["meta"][k] for k in sar_model.EXPECTED_META} == sar_model.EXPECTED_META
    # The trained metrics leave the look-alike class undefined: it was never supervised.
    assert np.isnan(blob["metrics"]["iou_lookalike"])
    state = loaded.network.state_dict()
    assert len(state) == len(blob["state_dict"]) == 492
    assert all(torch.equal(state[k], v) for k, v in blob["state_dict"].items())


def test_missing_and_altered_files_are_refused(tmp_path):
    with pytest.raises(SarError, match="model_missing"):
        sar_model.load(tmp_path / "absent.pt")
    altered = tmp_path / "altered.pt"
    altered.write_bytes(b"\0" * sar_model.CARD.size_bytes)
    with pytest.raises(SarError, match="model_integrity"):
        sar_model.load(altered)


CALLED = []


def record_call(value):
    """Harmless stand-in for code a malicious checkpoint would run on load."""
    CALLED.append(value)
    return value


class Payload:
    def __reduce__(self):
        return (record_call, ("executed",))


def test_restricted_loading_refuses_arbitrary_callables(tmp_path, monkeypatch):
    unsafe = tmp_path / "unsafe.pt"
    meta = dict(sar_model.EXPECTED_META) | {"normalisation": {"mean_db": -20, "std_db": 9}}
    torch.save({"state_dict": {}, "meta": meta, "x": Payload()}, unsafe, pickle_module=pickle)
    pinned_to(monkeypatch, unsafe)
    with pytest.raises(SarError, match="unsafe_checkpoint"):
        sar_model.load(unsafe)
    assert CALLED == []


def test_unexpected_metadata_is_refused(tmp_path, monkeypatch):
    other = tmp_path / "other.pt"
    meta = dict(sar_model.EXPECTED_META) | {"encoder": "resnet34",
                                            "normalisation": {"mean_db": -20, "std_db": 9}}
    torch.save({"state_dict": {}, "meta": meta}, other)
    pinned_to(monkeypatch, other)
    with pytest.raises(SarError, match="unexpected_checkpoint"):
        sar_model.load(other)


def upstream_prepare_input(sigma0_db, mean, std):
    """TideTrace `order_bands` + `prepare_input` (MIT), restated here as the reference."""
    a = np.asarray(sigma0_db, dtype=np.float32)
    medians = [float(np.nanmedian(b)) for b in a]
    a = a[np.argsort(medians, kind="stable")]
    cross = np.nan_to_num(a[0], nan=mean)
    co = np.nan_to_num(a[1], nan=mean)
    return (np.stack([cross, co, cross], axis=0) - mean) / std


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_preprocessing_matches_the_weights_own_code(order):
    rng = np.random.default_rng(1)
    vv = rng.normal(-18, 3, (40, 50))
    vh = rng.normal(-26, 3, (40, 50))
    invalid = np.zeros((40, 50), bool)
    invalid[5:9, 10:20] = True
    ours = sar_model.prepare(vv, vh, ~invalid, -20.85, 9.39)
    stack = np.stack([np.where(invalid, np.nan, vv), np.where(invalid, np.nan, vh)])[list(order)]
    expected = upstream_prepare_input(stack, -20.85, 9.39)
    assert ours.dtype == np.float32 and ours.shape == (3, 40, 50)
    np.testing.assert_allclose(ours, expected, atol=1e-5)
    assert np.all(ours[:, invalid] == 0)  # the training mean, standardized


def test_tiles_cover_every_pixel_and_stitching_is_exact_for_a_constant_network():
    assert sar_model.positions(512) == [0]
    assert sar_model.positions(1000) == [0, 448, 488]
    weight = sar_model.taper()
    assert weight.min() == pytest.approx(0.05**2) and weight.max() == 1

    class Constant(torch.nn.Module):
        def forward(self, x):
            logits = torch.tensor([0.2, -1.0, 1.5]).view(1, 3, 1, 1)
            return logits.expand(x.shape[0], 3, x.shape[2], x.shape[3])

    loaded = sar_model.Loaded(network=Constant(), device="cpu", mean_db=0, std_db=1, load_s=0)
    probs, tiles = sar_model.probabilities(np.zeros((3, 1000, 700), np.float32), loaded)
    expected = torch.softmax(torch.tensor([0.2, -1.0, 1.5]), 0).numpy()
    assert tiles == 3 * 2 and probs.shape == (3, 1000, 700)
    np.testing.assert_allclose(probs, expected[:, None, None] * np.ones((1, 1000, 700)),
                               rtol=1e-5)
    small, tiles = sar_model.probabilities(np.zeros((3, 100, 80), np.float32), loaded)
    assert tiles == 1 and small.shape == (3, 100, 80)  # reflect-padded to one tile


def test_model_specific_input_requirements():
    content = REAL.read_bytes()
    with pytest.raises(SarError, match="missing_polarization"):
        sar_model.check_model_input(read(content, "sigma0_db", "all_water", Polarizations(vv=1)))
    sar_model.check_model_input(read(content, "sigma0_db", "all_water", BOTH))


@needs_model
def test_real_scene_inference_is_deterministic_and_georeferenced(loaded):
    content = REAL.read_bytes()
    first, mask, classes = sar_model.segment(content, "sigma0_db", "all_water", BOTH, loaded)
    again, mask2, classes2 = sar_model.segment(content, "sigma0_db", "all_water", BOTH, loaded)
    assert np.array_equal(classes, classes2) and np.array_equal(mask, mask2)
    assert first.candidates == again.candidates

    info = first.detector
    assert info.kind == "pretrained" and info.method_id == sar_model.METHOD_ID
    assert info.experimental and info.inference["device"] == "cpu"
    assert info.inference["libraries"]["torch"].startswith("2.15")
    assert info.inference["channels"] == ["VH", "VV", "VH"]
    assert (info.inference["tile_px"], info.inference["overlap_px"]) == (512, 64)
    assert first.warnings == () and first.median_db["vh"] < first.median_db["vv"]
    limits = " ".join(sar_model.CARD.limitations)
    assert "Does not implement verified look-alike classification" in limits
    assert "overlap with the model's training images is unverified" in limits
    assert "analyst review" in limits
    assert info.model["sha256"] == sar_model.CARD.sha256 and info.model["licence"] == "MIT"
    assert info.tiles == 1 and info.runtime_s > 0 and info.peak_memory_mb > 0
    assert info.model["look_alike_pixels_diagnostic"] >= 0
    assert "not confirmed oil" in first.semantics
    assert classes.shape == mask.shape == (384, 384)
    assert set(np.unique(classes)) <= {0, 1}  # the crop has no invalid pixel
    assert info.model["oil_pixels"] == int((classes == 1).sum())

    with rasterio.open(REAL) as data:
        footprint = box(*rasterio.warp.transform_bounds(data.crs, "EPSG:4326", *data.bounds))
        transform, crs = data.transform, data.crs
    for candidate in first.candidates:
        polygon = shape(candidate.geometry)
        assert footprint.buffer(1e-6).contains(polygon)
        assert 0.5 <= candidate.mean_probability <= 1
        # The candidate's pixels in the rank mask are oil pixels of the model.
        assert np.all(classes[mask == candidate.rank] == 1)
    if first.candidates:
        rows, cols = np.nonzero(mask == 1)
        x, y = transform @ (cols.mean() + 0.5, rows.mean() + 0.5)
        lon, lat = rasterio.warp.transform(crs, "EPSG:4326", [x], [y])
        centre = shape(first.candidates[0].geometry).centroid
        assert abs(centre.x - lon[0]) < 0.01 and abs(centre.y - lat[0]) < 0.01


def test_real_fixture_provenance_is_recorded():
    record = json.loads(REAL.with_suffix(".json").read_text())
    assert record["data_mode"] == "real" and record["product_id"].startswith("S1A_IW_GRDH")
    assert "Copernicus Sentinel data" in record["license"]
    assert record["sha256"] == sar_model.sha256_file(REAL)
    with rasterio.open(REAL) as data:
        assert data.descriptions == ("VV", "VH") and data.tags()["units"] == "sigma0_db"
