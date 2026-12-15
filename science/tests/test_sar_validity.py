"""Per-channel validity (D126): VV-only detectors use VV validity; originals unchanged."""

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from atlas_science import sar_experimental as x
from atlas_science.sar import VALIDITY_SUFFIX, METHOD_ID, Polarizations, extract, read

BOTH = Polarizations(vv=1, vh=2)


def _raster(tmp_path, vh_nan_cols=32, dark=True):
    vv = np.full((128, 128), -20.0, dtype=np.float32)
    if dark:
        vv[40:90, 70:120] = -28.0  # a dark patch where VH is valid
        vv[40:90, 5:30] = -28.0  # a dark patch where VH is missing
    vh = vv - 7.0
    vh[:, :vh_nan_cols] = np.nan
    path = tmp_path / "s.tif"
    with rasterio.open(path, "w", driver="GTiff", width=128, height=128, count=2,
                       dtype="float32", crs="EPSG:32616", transform=from_origin(0, 1280, 10, 10),
                       nodata=np.nan) as f:
        f.write(np.stack([vv, vh]))
        f.set_band_description(1, "VV")
        f.set_band_description(2, "VH")
    return path.read_bytes()


def test_per_channel_keeps_vv_where_vh_is_missing_and_keeps_vh_missing(tmp_path):
    content = _raster(tmp_path)
    inter = read(content, "sigma0_db", "all_water", BOTH)
    per = read(content, "sigma0_db", "all_water", BOTH, validity="per_channel")
    assert inter.valid.mean() == pytest.approx(0.75)
    assert per.valid.all()
    assert per.valid_cross.mean() == pytest.approx(0.75)
    assert np.isnan(per.cross_db[:, :32]).all()  # missing stays missing, nothing substituted
    assert per.validity == "per_channel" and inter.validity == "intersection"


def test_intersection_default_is_the_evaluated_behaviour(tmp_path):
    content = _raster(tmp_path)
    a = read(content, "sigma0_db", "all_water", BOTH)
    b = read(content, "sigma0_db", "all_water", BOTH, validity="intersection")
    assert (a.valid == b.valid).all() and a.valid_cross is None


def test_vv_validity_is_versioned_in_the_method_id(tmp_path):
    content = _raster(tmp_path)
    d0, _ = extract(content, "sigma0_db", "all_water", polarizations=BOTH)
    d1, _ = extract(content, "sigma0_db", "all_water", polarizations=BOTH, validity="per_channel")
    assert d0.method_id == METHOD_ID and d1.method_id == METHOD_ID + VALIDITY_SUFFIX
    x0, _ = x.extract(content, "sigma0_db", "all_water", BOTH)
    x1, _ = x.extract(content, "sigma0_db", "all_water", BOTH, validity="per_channel")
    assert x1.method_id == x0.method_id + VALIDITY_SUFFIX


def test_noise_retained_input_gives_identical_masks(tmp_path):
    """When VH is valid wherever VV is (noise retained), both validity modes agree exactly."""
    content = _raster(tmp_path, vh_nan_cols=0)
    for run in (lambda v: extract(content, "sigma0_db", "all_water", polarizations=BOTH, validity=v),
                lambda v: x.extract(content, "sigma0_db", "all_water", BOTH, validity=v)):
        (_, m0), (_, m1) = run("intersection"), run("per_channel")
        assert (m0 == m1).all()
