"""Experimental SAR variants: behaviour on rasters built here, not accuracy."""

import numpy as np
import pytest
import torch

from atlas_science import sar, sar_experimental as x, sar_model
from test_sar import geotiff, scene
from test_sar_model import BOTH, REAL, loaded  # noqa: F401  (fixture)


def test_original_detectors_are_untouched_by_the_variants():
    db, water, _ = scene()
    content = geotiff(db, water)
    original, mask = sar.extract(content, "sigma0_db", "band_2")
    assert original.method_id == "atlas-sar/dark-region-1"
    variant, _ = x.extract(content, "sigma0_db", "band_2")
    assert variant.method_id == "atlas-sar/dark-region-x1" and variant.detector.experimental
    again, mask2 = sar.extract(content, "sigma0_db", "band_2")
    assert again == original and np.array_equal(mask, mask2)


def test_multiscale_classical_finds_the_dark_region_and_reports_diagnostics():
    db, water, ellipse = scene()
    detection, mask = x.extract(geotiff(db, water), "sigma0_db", "band_2")
    [candidate] = detection.candidates
    assert mask[100, 100] == 1 and mask[50, 15] == 0
    assert candidate.pixels == pytest.approx(ellipse.sum(), rel=0.25)
    [diag] = detection.detector.inference["candidate_diagnostics"]
    assert diag["elongation"] > 2 and diag["border_fraction"] == 0 and diag["flags"] == []


def test_thin_low_contrast_streak_needs_hysteresis():
    rng = np.random.default_rng(1)
    db = -14 + rng.normal(0, 0.5, (200, 200))
    db[95:100, 20:180] -= 3.0  # 5 px wide, 3 dB: below the 4 dB seed threshold
    db[96:99, 90:110] -= 2.0  # a darker core seeds it
    content = geotiff(db)
    no_grow, _ = x.extract(content, "sigma0_db", "all_water",
                           variant=x.ClassicalVariant(grow_db=None))
    grown, mask = x.extract(content, "sigma0_db", "all_water")
    assert sum(c.pixels for c in grown.candidates) > 2 * sum(c.pixels for c in no_grow.candidates)
    assert mask[97, 30] > 0


def test_border_candidates_are_flagged_and_only_dropped_when_asked():
    db, water, _ = scene()
    db[:, 30:45] -= 8  # dark band beside the land edge
    content = geotiff(db, water)
    detection, _ = x.extract(content, "sigma0_db", "band_2")
    flagged = [d for d in detection.detector.inference["candidate_diagnostics"]
               if "BORDER_INFLUENCED" in d["flags"]]
    assert flagged
    kept, mask = x.extract(content, "sigma0_db", "band_2",
                           variant=x.ClassicalVariant(suppress_border_fraction=0.5))
    assert kept.detector.inference["suppressed_border_candidates"] == len(flagged)
    assert len(kept.candidates) == len(detection.candidates) - len(flagged)
    assert sorted({int(v) for v in np.unique(mask)} - {0}) == [c.rank for c in kept.candidates]


def test_edge_distance_counts_the_raster_edge_and_invalid_pixels():
    valid = np.ones((9, 9), bool)
    valid[4, 4] = False
    d = x.edge_distance(valid)
    assert d[0, 0] == 1 and d[4, 4] == 0 and d[4, 3] == 1 and d[2, 2] == pytest.approx(np.sqrt(8))


def test_range_detrend_removes_a_column_gradient_and_keeps_the_median():
    rng = np.random.default_rng(0)
    db = -20 + np.linspace(-3, 3, 300)[None, :] + rng.normal(0, 0.3, (100, 300))
    valid = np.ones_like(db, bool)
    flat = x.range_detrend(db, valid)
    assert abs(np.polyfit(np.arange(300), flat.mean(0), 1)[0]) < 1e-3
    assert np.median(flat) == pytest.approx(np.median(db), abs=0.05)


class Constant(torch.nn.Module):
    """Oil wherever the first channel is above zero."""

    def forward(self, t):
        oil = (t[:, :1] > 0).float() * 4
        return torch.cat([torch.zeros_like(oil) + 1, torch.zeros_like(oil), oil], 1)


def test_no_data_aware_stitching_skips_empty_tiles_and_weights_by_support():
    model = sar_model.Loaded(network=Constant(), device="cpu", mean_db=0, std_db=1, load_s=0)
    xin = np.full((3, 600, 1100), -1.0, np.float32)
    valid = np.ones((600, 1100), bool)
    valid[:, 900:] = False  # last tile column mostly empty
    _, original_tiles = sar_model.probabilities(xin, model)
    probs, used = x.probabilities(xin, valid, model, x.ModelVariant())
    assert used <= original_tiles and probs.shape == (3, 600, 1100)
    np.testing.assert_allclose(probs.sum(0), 1, rtol=1e-5)
    fully_invalid = np.zeros((600, 1100), bool)
    probs, used = x.probabilities(xin, fully_invalid, model, x.ModelVariant())
    assert used == 0 and (probs[2] == 0).all()


def test_pretrained_variant_on_the_real_crop_is_deterministic(loaded):  # noqa: F811
    content = REAL.read_bytes()
    first, mask, classes = x.segment(content, "sigma0_db", "all_water", BOTH, loaded)
    again, mask2, classes2 = x.segment(content, "sigma0_db", "all_water", BOTH, loaded)
    assert np.array_equal(mask, mask2) and first.candidates == again.candidates
    assert first.method_id.startswith("atlas-sar/tidetrace-x1@")
    assert first.detector.experimental and "EXPERIMENTAL" in first.semantics
    assert first.detector.model["sha256"] == sar_model.CARD.sha256
    # The crop has no invalid pixel: support weighting with full support equals the original.
    original, omask, oclasses = sar_model.segment(content, "sigma0_db", "all_water", BOTH, loaded)
    assert np.array_equal(classes, oclasses)
