"""Observation suitability and the physics-aware detector on synthetic inputs (D126)."""

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from atlas_science import sar_physics as ph
from atlas_science import sar_suitability as su


def _db(power):
    return 10 * np.log10(power)


def test_suitability_classes_follow_the_damping_margin():
    nesz = np.full((400, 400), -25.0)
    valid = np.ones_like(nesz, bool)
    for margin, expected in ((8.0, "SUITABLE"), (4.0, "LIMITED"), (1.0, "INSUFFICIENT")):
        # background power B with (B - N) / N = margin  =>  B = N (1 + 10^(margin/10))
        bg = _db(10 ** (-2.5) * (1 + 10 ** (margin / 10)))
        r = su.assess(np.full_like(nesz, bg), valid, 10.0, nesz)
        assert r.scene_class == expected, (margin, r.fractions)


def test_suitability_without_noise_annotation_is_not_assessed_and_wind_is_context_only():
    vv = np.full((100, 100), -20.0)
    valid = np.ones_like(vv, bool)
    assert su.assess(vv, valid, 10.0).scene_class == "NOT_ASSESSED"
    nesz = np.full_like(vv, -30.0)
    calm = su.assess(vv, valid, 10.0, nesz, wind_ms=1.0)
    windy = su.assess(vv, valid, 10.0, nesz, wind_ms=7.0)
    assert calm.scene_class == windy.scene_class  # low wind never changes the class
    assert calm.wind_context[0].startswith("LOW_WIND")


def _scene(tmp_path, patch_db, vh=True):
    rng = np.random.default_rng(0)
    vv = -18.0 + rng.normal(0, 0.5, (300, 300))
    vv[120:180, 100:220] = patch_db + rng.normal(0, 0.5, (60, 120))
    bands = [vv, vv - 7.0 if vh else np.full_like(vv, np.nan)]
    path = tmp_path / "s.tif"
    with rasterio.open(path, "w", driver="GTiff", width=300, height=300, count=2,
                       dtype="float32", crs="EPSG:32616", transform=from_origin(0, 3000, 10, 10),
                       nodata=np.nan) as f:
        f.write(np.stack(bands).astype(np.float32))
    return path.read_bytes()


def test_reliable_dark_patch_is_extracted_and_assessed(tmp_path):
    content = _scene(tmp_path, -25.0, vh=False)  # VH missing everywhere: not required
    nesz = np.full((300, 300), -35.0)
    det, mask, inn = ph.extract(content, "sigma0_db", "all_water", nesz_db=nesz)
    assert len(det.candidates) == 1 and det.method_id == ph.METHOD_FAMILY
    q = ph.assess_candidates(det, mask, inn, nesz)
    assert q[0]["tier"] == "SUPPORTED" and q[0]["reliable_fraction"] > 0.9


def test_noise_floor_pixels_are_never_seeds(tmp_path):
    content = _scene(tmp_path, -25.0)
    nesz = np.full((300, 300), -24.0)  # the dark patch is at or below the noise floor
    det, mask, inn = ph.extract(content, "sigma0_db", "all_water", nesz_db=nesz)
    assert len(det.candidates) == 0
    det2, _, _ = ph.extract(content, "sigma0_db", "all_water")  # no annotation: not assessed
    assert len(det2.candidates) == 1
