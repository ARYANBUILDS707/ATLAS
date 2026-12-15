"""atlas-sar/v2: representation, no-data handling and checkpoint checks (D124)."""

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from atlas_science import sar_v2  # noqa: E402
from atlas_science.sar import SarError  # noqa: E402


def test_block_average_is_in_linear_power_and_respects_validity():
    db = np.array([[0.0, -10.0], [-10.0, -10.0]], dtype=np.float32)
    valid = np.array([[True, True], [True, False]])
    out, ok, factor = sar_v2.to_model_grid(db, valid, 10.0)
    assert factor == 2 and ok.all()
    assert out[0, 0] == pytest.approx(10 * np.log10((1 + 0.1 + 0.1) / 3), abs=1e-5)
    _, ok, _ = sar_v2.to_model_grid(db, np.array([[True, False], [False, False]]), 10.0)
    assert not ok.any()  # one valid pixel of four is below the half-valid rule


def test_native_resolution_is_untouched_and_back_projection_restores_shape():
    db = np.zeros((5, 7), dtype=np.float32)
    out, ok, factor = sar_v2.to_model_grid(db, np.ones_like(db, bool), 19.5)
    assert factor == 1 and out is db
    grid = np.arange(12).reshape(3, 4)
    assert sar_v2.from_model_grid(grid, 2, (5, 7)).shape == (5, 7)


def test_normalize_zeroes_invalid_pixels_and_carries_validity():
    db = np.full((4, 4), -20.0, dtype=np.float32)
    valid = np.ones((4, 4), bool)
    valid[0] = False
    x = sar_v2.normalize(db, np.full_like(db, 2.0), valid, -18.0, 4.0, 2.0)
    assert x.shape == (3, 4, 4)
    assert (x[:, 0] == 0).all()
    assert x[0, 1, 0] == pytest.approx(-0.5) and x[1, 1, 0] == pytest.approx(1.0)


def test_local_contrast_is_relative_and_ignores_invalid_pixels():
    db = np.full((200, 200), -20.0, dtype=np.float32)
    db[90:110, 90:110] = -28.0
    valid = np.ones_like(db, bool)
    valid[:, :20] = False
    db[:, :20] = 99.0  # must not leak into the background mean
    c = sar_v2.local_contrast(db, valid)
    assert c[100, 100] < -6.0 and abs(c[100, 30]) < 1.0
    assert (c[:, :20] == 0).all()
    shifted = sar_v2.local_contrast(db - 5.0, valid)
    assert np.allclose(c[valid], shifted[valid], atol=1e-4)  # a global gain does not change it


@pytest.mark.parametrize("arch", ["tinyunet", "unet_effb0"])
def test_probability_is_zero_on_invalid_support_and_shape_is_kept(arch):
    network = sar_v2.build(arch).eval()
    db = np.full((300, 520), -18.0, dtype=np.float32)
    valid = np.ones_like(db, bool)
    valid[:, 400:] = False
    x = sar_v2.features(db, valid, {"mean_db": -18.0, "std_db": 4.0, "contrast_std_db": 2.0})
    p, tiles = sar_v2.probability(network, x)
    assert p.shape == db.shape
    assert (p[:, 400:] == 0).all() and np.isfinite(p).all()
    assert tiles >= 1


def test_load_refuses_foreign_or_mismatched_checkpoints(tmp_path):
    path = tmp_path / "m.pt"
    torch.save({"meta": {"method_family": "other"}, "state_dict": {}}, path)
    with pytest.raises(SarError) as error:
        sar_v2.load(path)
    assert error.value.reason == "unexpected_checkpoint"
    with pytest.raises(SarError) as error:
        sar_v2.load(path, expected_sha256="0" * 64)
    assert error.value.reason == "model_integrity"
    with pytest.raises(SarError):
        sar_v2.load(tmp_path / "missing.pt")


def test_round_trip_checkpoint_loads_with_weights_only(tmp_path):
    network = sar_v2.build("tinyunet")
    meta = {"method_family": "atlas-sar/v2", "arch": "tinyunet", "mean_db": -18.0,
            "std_db": 4.0, "threshold": 0.5}
    path = tmp_path / "t.pt"
    torch.save({"meta": meta, "state_dict": network.state_dict()}, path)
    loaded = sar_v2.load(path, expected_sha256=sar_v2.sha256_file(path))
    assert loaded.method_id.startswith("atlas-sar/v2-tinyunet@")
