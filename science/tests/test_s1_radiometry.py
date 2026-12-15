"""atlas-s1-grd/2 radiometry on hand-computed inputs (D125)."""

import numpy as np
import pytest

from atlas_science import s1_radiometry as rad
from atlas_science.sar import Polarizations, read


def test_sigma0_methods_and_status_on_known_numbers():
    dn = np.array([[0, 10, 9], [3, 20, 10]], dtype=np.uint16)
    a = np.full(dn.shape, 10.0)
    noise = np.full(dn.shape, 50.0)  # DN^2 units
    covered = np.ones(dn.shape, bool)
    # DN^2 = [0, 100, 81 / 9, 400, 100]; corrected = [-50, 50, 31 / -41, 350, 50]
    a_ = rad.sigma0(dn, a, noise, "with-noise", covered)
    b_ = rad.sigma0(dn, a, noise, "nr-nan", covered)
    c_ = rad.sigma0(dn, a, noise, "nr-snap-clip", covered)
    assert np.isnan(a_[0, 0]) and a_[0, 1] == pytest.approx(1.0) and a_[1, 0] == pytest.approx(0.09)
    assert b_[0, 1] == pytest.approx(0.5) and np.isnan(b_[1, 0]) and b_[1, 1] == pytest.approx(3.5)
    assert c_[1, 0] == pytest.approx(rad.SNAP_CLIP_FLOOR_DN2 / 100) and np.isnan(c_[0, 0])
    status = rad.classify(dn, noise, covered)
    assert status.tolist() == [[rad.OUTSIDE_FOOTPRINT, rad.RELIABLE, rad.LOW_SNR],
                               [rad.NOISE_FLOOR, rad.RELIABLE, rad.RELIABLE]]


def test_enclosed_zero_dn_is_missing_not_outside_footprint():
    dn = np.ones((5, 5), dtype=np.uint16)
    dn[2, 2] = 0
    dn[0, :] = 0
    status = rad.footprint_status(dn)
    assert status[2, 2] == rad.MISSING and (status[0] == rad.OUTSIDE_FOOTPRINT).all()


def test_snap_clip_keeps_noise_unknown_pixels_uncorrected():
    dn = np.array([[10, 10]], dtype=np.uint16)
    out = rad.sigma0(dn, np.ones((1, 2)), np.array([[150.0, 0.0]]), "nr-snap-clip",
                     np.array([[True, False]]))
    assert out[0, 0] == pytest.approx(rad.SNAP_CLIP_FLOOR_DN2) and out[0, 1] == pytest.approx(100.0)
    status = rad.classify(dn, np.array([[150.0, 0.0]]), np.array([[True, False]]))
    assert status.tolist() == [[rad.NOISE_FLOOR, rad.NOISE_UNKNOWN]]


NOISE_XML = b"""<noise>
 <noiseRangeVectorList>
  <noiseRangeVector><azimuthTime>2024-01-01T00:00:00</azimuthTime><line>0</line>
   <pixel>0 4 8</pixel><noiseRangeLut>10 20 30</noiseRangeLut></noiseRangeVector>
  <noiseRangeVector><azimuthTime>2024-01-01T00:00:10</azimuthTime><line>10</line>
   <pixel>0 4 8</pixel><noiseRangeLut>30 40 50</noiseRangeLut></noiseRangeVector>
 </noiseRangeVectorList>
 <noiseAzimuthVectorList>
  <noiseAzimuthVector><swath>IW1</swath><firstAzimuthLine>0</firstAzimuthLine>
   <firstRangeSample>0</firstRangeSample><lastAzimuthLine>10</lastAzimuthLine>
   <lastRangeSample>5</lastRangeSample><line>0 10</line><noiseAzimuthLut>1 2</noiseAzimuthLut>
  </noiseAzimuthVector>
 </noiseAzimuthVectorList>
</noise>"""


def test_snap_noise_grid_by_block_time_and_extrapolation():
    t0 = rad._time("2024-01-01T00:00:00")
    rows, cols = np.array([0.0, 5.0, 10.0]), np.array([0.0, 2.0, 5.0, 8.0])
    grid, covered = rad.noise_grid_snap(NOISE_XML, rows, cols, t0, 1.0)
    assert covered[:, :3].all() and not covered[:, 3].any() and (grid[:, 3] == 0).all()
    # line 5: range noise halfway between vectors (20 + 5 * 2.5 at pixel 5), azimuth LUT 1.5
    assert grid[1, 2] == pytest.approx(((22.5 + 42.5) / 2) * 1.5)
    assert grid[0, 1] == pytest.approx(15.0 * 1.0)
    legacy = rad.noise_grid_legacy(NOISE_XML, rows, cols)
    assert legacy[1, 3] == pytest.approx(40.0)  # outside the block: range noise only
    assert legacy[1, 2] == pytest.approx(grid[1, 2])


def test_calibration_lut_is_bilinear():
    xml = b"""<c><calibrationVector><line>0</line><pixel>0 10</pixel><sigmaNought>100 200</sigmaNought>
    </calibrationVector><calibrationVector><line>10</line><pixel>0 10</pixel>
    <sigmaNought>300 400</sigmaNought></calibrationVector></c>"""
    grid = rad.calibration_grid(xml, np.array([5.0]), np.array([5.0]))
    assert grid[0, 0] == pytest.approx(250.0)


def test_validity_diagnostics_separates_internal_holes_from_border():
    finite = np.ones((10, 10), bool)
    finite[:, 0] = False  # border
    finite[5, 5] = False  # internal hole
    status = np.full((10, 10), rad.RELIABLE, dtype=np.uint8)
    status[5, 5] = rad.NOISE_FLOOR
    d = rad.validity_diagnostics(finite, finite, status, status)
    assert d["vv_border_invalid"] == pytest.approx(0.1) and d["vv_internal_invalid"] == pytest.approx(0.01)
    assert d["vv_noise_floor"] == pytest.approx(0.01)


def test_declaring_vh_shrinks_vv_validity_in_the_original_reader(tmp_path):
    """Finding of D125: with VH declared, invalid VH removes usable VV pixels (unchanged here)."""
    import rasterio
    from rasterio.transform import from_origin

    vv = np.full((64, 64), -20.0, dtype=np.float32)
    vh = vv - 7.0
    vh[:, :32] = np.nan  # below the noise floor after noise removal
    path = tmp_path / "s.tif"
    with rasterio.open(path, "w", driver="GTiff", width=64, height=64, count=2, dtype="float32",
                       crs="EPSG:32616", transform=from_origin(0, 640, 10, 10), nodata=np.nan) as f:
        f.write(np.stack([vv, vh]))
    content = path.read_bytes()
    both = read(content, "sigma0_db", "all_water", Polarizations(vv=1, vh=2))
    vv_only = read(content, "sigma0_db", "all_water", Polarizations(vv=1))
    assert both.valid.mean() == pytest.approx(0.5) and vv_only.valid.mean() == pytest.approx(1.0)
