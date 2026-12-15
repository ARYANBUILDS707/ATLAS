"""SAR dark-region extraction on rasters built here. These check behaviour, not detection accuracy:
no labelled SAR data is used."""

import numpy as np
import pytest
from pyproj import Geod, Transformer
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import Point, shape

from atlas_science.sar import (
    METHOD_ID,
    Polarizations,
    SarConfig,
    SarError,
    annotation_coverage,
    extract,
    inspect,
    read,
)

PIXEL_M = 100.0
ORIGIN = (600_000.0, 1_450_000.0)  # UTM 42N, about 68.9E 13.1N


def geotiff(*bands, crs="EPSG:32642", transform=None, nodata=None) -> bytes:
    height, width = bands[0].shape
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff", width=width, height=height, count=len(bands), dtype="float32",
            crs=crs, transform=transform or from_origin(*ORIGIN, PIXEL_M, PIXEL_M), nodata=nodata,
        ) as data:
            for index, band in enumerate(bands, start=1):
                data.write(band.astype("float32"), index)
        return memory.read()


def scene(seed=3):
    """200 x 200 pixels of sea at -14 dB with an 8 dB darker ellipse, land and a no-data hole."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:200, 0:200]
    db = -14 + rng.normal(0, 0.8, (200, 200))
    ellipse = ((x - 100) / 25) ** 2 + ((y - 100) / 8) ** 2 <= 1
    db[ellipse] -= 8
    water = np.ones((200, 200))
    water[:, :30] = 0
    db[40:60, 5:25] = -25  # dark, but on land
    db[150:170, 150:170] = np.nan
    return db, water, ellipse


def test_finds_the_dark_region_with_its_area_and_position():
    db, water, ellipse = scene()
    detection, mask = extract(geotiff(db, water), "sigma0_db", "band_2")

    assert detection.method_id == METHOD_ID
    [candidate] = detection.candidates
    assert candidate.area_m2 == pytest.approx(ellipse.sum() * PIXEL_M**2, rel=0.1)
    assert candidate.mean_contrast_db == pytest.approx(7.5, abs=1.5)
    assert not candidate.touches_invalid_edge
    assert mask.max() == 1 and mask[100, 100] == 1 and mask[50, 15] == 0

    lon, lat = Transformer.from_crs("EPSG:32642", "EPSG:4326", always_xy=True).transform(
        ORIGIN[0] + 100.5 * PIXEL_M, ORIGIN[1] - 100.5 * PIXEL_M)
    polygon = shape(candidate.geometry)
    assert polygon.contains(Point(lon, lat))
    centre = polygon.centroid
    assert Geod(ellps="WGS84").inv(lon, lat, centre.x, centre.y)[2] < 150


def test_linear_power_gives_the_same_regions_and_repeats_exactly():
    db, water, _ = scene()
    from_db, mask_db = extract(geotiff(db, water), "sigma0_db", "band_2")
    linear = np.where(np.isnan(db), np.nan, 10 ** (db / 10))
    from_linear, mask_linear = extract(geotiff(linear, water), "sigma0_linear", "band_2")
    again, _ = extract(geotiff(db, water), "sigma0_db", "band_2")

    assert np.array_equal(mask_db, mask_linear)
    assert again == from_db
    assert from_linear.candidates[0].area_m2 == from_db.candidates[0].area_m2


def test_land_and_no_data_are_not_detected_and_small_blobs_are_counted_not_kept():
    db, water, _ = scene()
    db[20:23, 180:183] -= 10  # 0.09 km2
    detection, mask = extract(geotiff(db, water), "sigma0_db", "band_2")
    assert len(detection.candidates) == 1
    assert detection.components_below_min_area >= 1
    assert mask[:, :30].sum() == 0 and mask[150:170, 150:170].sum() == 0
    assert 0.8 < detection.valid_fraction < 0.9


def test_uniform_sea_has_no_candidate():
    db = -14 + np.random.default_rng(1).normal(0, 0.8, (100, 100))
    detection, mask = extract(geotiff(db), "sigma0_db", "all_water")
    assert detection.candidates == () and mask.sum() == 0


def test_nodata_value_is_honoured():
    db, water, _ = scene()
    db = np.where(np.isnan(db), -9999.0, db)
    detection, mask = extract(geotiff(db, water, nodata=-9999.0), "sigma0_db", "band_2")
    assert len(detection.candidates) == 1 and mask[160, 160] == 0


def test_geographic_crs_pixel_size_is_in_metres():
    db, water, _ = scene()
    content = geotiff(db, water, crs="EPSG:4326", transform=from_origin(68.0, 14.0, 0.001, 0.001))
    header = inspect(content)
    assert header.pixel_height_m == pytest.approx(110.574, rel=1e-3)
    assert header.pixel_width_m == pytest.approx(108.2, rel=5e-3)
    assert len(extract(content, "sigma0_db", "band_2")[0].candidates) == 1


@pytest.mark.parametrize(
    ("content", "units", "water", "reason"),
    [
        (b"not a tiff at all", "sigma0_db", "all_water", "unsupported_format"),
        (b"II*\x00garbage", "sigma0_db", "all_water", "unreadable"),
        (geotiff(scene()[0], crs=None), "sigma0_db", "all_water", "missing_crs"),
        (geotiff(scene()[0]), "sigma0_linear", "all_water", "units_mismatch"),
        (geotiff(10 ** (scene()[0] / 10)), "sigma0_db", "all_water", "units_mismatch"),
        (geotiff(scene()[0]), "sigma0_db", "band_2", "missing_water_mask"),
        (geotiff(scene()[0], scene()[0]), "sigma0_db", "band_2", "invalid_water_mask"),
        (geotiff(scene()[0], np.zeros((200, 200))), "sigma0_db", "band_2", "no_valid_pixels"),
    ],
)
def test_unusable_inputs_are_refused_with_a_reason(content, units, water, reason):
    with pytest.raises(SarError) as error:
        extract(content, units, water)
    assert error.value.reason == reason


def test_the_settings_are_the_documented_ones():
    assert SarConfig().model_dump() == {
        "speckle_window_px": 3, "background_window_m": 5000.0, "contrast_db": 4.0,
        "opening_px": 1, "closing_px": 2, "min_area_m2": 250_000.0, "max_candidates": 20,
    }


# Declared polarization bands (M4.2). The water mask is always its own band.


def labelled(*bands, names=()):
    content = geotiff(*bands)
    if not names:
        return content
    with MemoryFile(content) as memory:
        with memory.open() as data:
            profile, values = data.profile, data.read()
    with MemoryFile() as memory:
        with memory.open(**profile) as data:
            data.write(values)
            for index, name in enumerate(names, start=1):
                data.set_band_description(index, name)
        return memory.read()


def dual(vh_offset=-8.0):
    db, water, ellipse = scene()
    return db, db + vh_offset, water, ellipse


def test_declared_vv_vh_and_water_band_are_read_by_role():
    vv, vh, water, _ = dual()
    content = labelled(vv, vh, water, names=("VV", "VH", "water"))
    data = read(content, "sigma0_db", "band_3", Polarizations(vv=1, vh=2))
    assert data.polarizations == {"vv": 1, "vh": 2}
    assert data.descriptions == ("VV", "VH", "water")
    assert not data.valid[:, :30].any() and data.valid[100, 100]
    assert np.allclose(data.cross_db[data.valid], data.co_db[data.valid] - 8, atol=1e-4)
    # Order in the file does not matter when declared.
    swapped = labelled(vh, vv, names=("VH", "VV"))
    assert read(swapped, "sigma0_db", "all_water", Polarizations(vv=2, vh=1)).polarizations == {
        "vv": 2, "vh": 1}


def test_classical_on_declared_vv_matches_the_legacy_single_band():
    vv, vh, water, _ = dual()
    legacy, legacy_mask = extract(geotiff(vv, water), "sigma0_db", "band_2")
    declared, mask = extract(labelled(vh, vv, water, names=("VH", "VV", "")), "sigma0_db",
                             "band_3", polarizations=Polarizations(vv=2, vh=1))
    assert declared.candidates == legacy.candidates and np.array_equal(mask, legacy_mask)
    assert declared.detector.kind == "classical" and legacy.polarizations is None


@pytest.mark.parametrize(("names", "declared", "water", "reason"), [
    (("VH", "VV"), Polarizations(vv=1, vh=2), "all_water", "band_identity_mismatch"),
    (("VV", "VH", "VV"), Polarizations(vv=1, vh=2), "band_3", "band_identity_mismatch"),
    ((), Polarizations(vv=1, vh=2), "band_2", "band_conflict"),
    ((), Polarizations(vv=1, vh=4), "all_water", "missing_band"),
    ((), Polarizations(vh=2), "all_water", "missing_polarization"),
    ((), Polarizations(), "all_water", "missing_polarization"),
])
def test_band_roles_are_checked(names, declared, water, reason):
    vv, vh, mask, _ = dual()
    content = labelled(vv, vh, mask, names=names) if names else geotiff(vv, vh, mask)
    with pytest.raises(SarError) as raised:
        read(content, "sigma0_db", water, declared)
    assert raised.value.reason == reason


def test_a_vh_median_not_below_vv_is_a_warning_not_a_refusal():
    vv, vh, _, _ = dual()
    usual = read(geotiff(vv, vh), "sigma0_db", "all_water", Polarizations(vv=1, vh=2))
    assert usual.warnings == ()
    assert usual.median_db["vh"] == pytest.approx(usual.median_db["vv"] - 8, abs=0.01)
    # Near the noise floor both bands can be equally dark, or the bands may be swapped: the
    # scene is accepted, and the medians and a warning are recorded for the analyst.
    for brighter in (vv, vv + 3):
        data = read(geotiff(vv, brighter), "sigma0_db", "all_water", Polarizations(vv=1, vh=2))
        assert data.warnings[0].startswith("VH_NOT_DARKER_THAN_VV")
    detection, _ = extract(geotiff(vv, vv + 3), "sigma0_db", "all_water",
                           polarizations=Polarizations(vv=1, vh=2))
    assert detection.warnings and detection.median_db["vh"] > detection.median_db["vv"]
    assert detection.detector.inference["contrast_db"] == 4.0


def test_vh_is_never_invented():
    vv, _, _, _ = dual()
    single = read(geotiff(vv), "sigma0_db", "all_water", Polarizations(vv=1))
    assert single.cross_db is None and single.median_db == {"vv": pytest.approx(-14, abs=0.2)}
    legacy, _ = extract(geotiff(vv), "sigma0_db", "all_water")
    assert legacy.median_db is None and legacy.detector.inference["band"] == "band 1"


def test_units_and_no_data_apply_to_each_polarization():
    vv, vh, _, _ = dual()
    with pytest.raises(SarError, match="units_mismatch"):
        read(geotiff(vv, 10 ** (vh / 10)), "sigma0_db", "all_water", Polarizations(vv=1, vh=2))
    linear = read(geotiff(10 ** (vv / 10), 10 ** (vh / 10)), "sigma0_linear", "all_water",
                  Polarizations(vv=1, vh=2))
    holes = np.isnan(vv) | np.isnan(vh)
    assert not linear.valid[holes].any()
    np.testing.assert_allclose(linear.cross_db[linear.valid], vh[linear.valid], atol=1e-4)
    vh_hole = vh.copy()
    vh_hole[10:20, 40:60] = np.nan  # a hole in VH alone invalidates those pixels
    data = read(geotiff(vv, vh_hole), "sigma0_db", "all_water", Polarizations(vv=1, vh=2))
    assert not data.valid[10:20, 40:60].any()


def test_three_band_rasters_are_accepted_and_four_are_not():
    vv, vh, water, _ = dual()
    assert inspect(geotiff(vv, vh, water)).bands == 3
    with pytest.raises(SarError, match="unsupported_bands"):
        inspect(geotiff(vv, vh, water, water))


# Manual annotation coverage (analyst-drawn polygons must lie on valid SAR pixels).


def utm_polygon_to_wgs84(x0, y0, x1, y1):
    to = Transformer.from_crs("EPSG:32642", "EPSG:4326", always_xy=True)
    ring = [to.transform(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]
    return {"type": "Polygon", "coordinates": [ring]}


def test_annotation_on_valid_pixels_is_fully_covered():
    vv, vh, _, _ = dual()
    content = geotiff(vv, vh)
    x, y = ORIGIN[0] + 80 * PIXEL_M, ORIGIN[1] - 90 * PIXEL_M  # well inside, away from the hole
    result = annotation_coverage(content, utm_polygon_to_wgs84(x, y - 1000, x + 2000, y),
                                 Polarizations(vv=1, vh=2))
    assert result["inside_raster"] and result["valid_fraction"] == 1.0
    assert result["pixels"] == pytest.approx(200, abs=30) and result["passed"]


def test_annotation_over_no_data_or_outside_the_raster_fails():
    vv, vh, _, _ = dual()  # no-data hole at rows and columns 150-170
    content = geotiff(vv, vh)
    hole = utm_polygon_to_wgs84(ORIGIN[0] + 145 * PIXEL_M, ORIGIN[1] - 175 * PIXEL_M,
                                ORIGIN[0] + 175 * PIXEL_M, ORIGIN[1] - 145 * PIXEL_M)
    over_hole = annotation_coverage(content, hole, Polarizations(vv=1, vh=2))
    assert over_hole["inside_raster"] and over_hole["valid_fraction"] < 1 and not over_hole["passed"]
    outside = utm_polygon_to_wgs84(ORIGIN[0] - 5000, ORIGIN[1] + 1000, ORIGIN[0] + 1000,
                                   ORIGIN[1] - 1000)
    beyond = annotation_coverage(content, outside, Polarizations(vv=1, vh=2))
    assert not beyond["inside_raster"] and not beyond["passed"]
    with pytest.raises(SarError, match="invalid_geometry"):
        annotation_coverage(content, {"type": "Point", "coordinates": [68.9, 13.1]}, None)
