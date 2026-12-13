"""Seeding, density, mass regions, artifacts and the orchestration."""

import io
import json
import math
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import shapely
import xarray as xr
from conftest import WHEN, field_of
from pyproj import Geod
from shapely.geometry import MultiPolygon, Polygon, box, shape

from atlas_science.artifacts import build_artifacts, write_directory
from atlas_science.backtrack import backtrack
from atlas_science.config import ScientificConfig
from atlas_science.density import Grid, Quality, compute_density, mass_region
from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.preflight import PreflightFailed
from atlas_science.seeding import seed_particles

GEOD = Geod(ellps="WGS84")
REPO = Path(__file__).resolve().parents[2]
SLICK = box(71.98, 14.99, 72.02, 15.01)


@pytest.fixture
def configure(config_data):
    def build(still=False, **sections) -> ScientificConfig:
        if still:  # no uncertainty: the cloud only translates
            config_data["transport"].update(
                windage_min=0, windage_max=0, current_bias_sigma_ms=0, current_bias_bound_ms=0,
                diffusivity_min_m2_s=0, diffusivity_max_m2_s=0)
        for section, values in sections.items():
            config_data[section].update(values)
        return ScientificConfig.model_validate(config_data)

    return build


def eastward(name, t, lat, lon):
    return np.full(t.shape, 0.3 if name == "u_current" else 0.0)


# Seeding


def inside(geometry, particles) -> bool:
    return bool(shapely.intersects_xy(geometry, particles.lon, particles.lat).all())


def test_particles_are_uniform_by_area():
    triangle = Polygon([(72.0, 15.0), (72.2, 15.0), (72.0, 15.2)])
    particles = seed_particles(triangle, 10, 2000, seed=1)
    assert inside(triangle, particles)
    # The corner triangle with half the side holds a quarter of the area.
    corner = shapely.intersects_xy(
        Polygon([(72.0, 15.0), (72.1, 15.0), (72.0, 15.1)]), particles.lon, particles.lat)
    assert corner.mean() == pytest.approx(0.25, abs=0.01)
    centroid = triangle.centroid
    assert particles.lon.mean() == pytest.approx(centroid.x, abs=0.001)
    assert particles.lat.mean() == pytest.approx(centroid.y, abs=0.001)


def test_holes_receive_nothing_and_parts_receive_their_area_share():
    hole = box(72.02, 15.02, 72.08, 15.08)
    holed = Polygon(box(72.0, 15.0, 72.1, 15.1).exterior.coords, [hole.exterior.coords])
    particles = seed_particles(holed, 10, 500, seed=2)
    assert inside(holed, particles)
    assert not shapely.contains_xy(hole, particles.lon, particles.lat).any()

    small, large = box(72.0, 15.0, 72.01, 15.01), box(72.1, 15.0, 72.13, 15.01)  # 1 : 3
    two = seed_particles(MultiPolygon([small, large]), 10, 100, seed=3)
    assert inside(MultiPolygon([small, large]), two)
    for member in range(10):  # within one particle of 25 in every member
        count = shapely.intersects_xy(small, two.lon[two.member == member],
                                      two.lat[two.member == member]).sum()
        assert count in (24, 25, 26)


def test_thin_and_concave_shapes_keep_every_particle_inside():
    sliver = Polygon([(72, 15), (72.3, 15.3), (72.3001, 15.3), (72.0001, 15)])
    crescent = shapely.buffer(shapely.Point(72, 15), 0.1).difference(
        shapely.buffer(shapely.Point(72.05, 15), 0.09))
    for geometry in (sliver, crescent):
        assert inside(geometry, seed_particles(geometry, 5, 200, seed=4))


def test_allocation_weights_and_repeatability():
    particles = seed_particles(SLICK, 10, 100, seed=5)
    assert np.bincount(particles.member).tolist() == [100] * 10
    assert particles.weight.sum() == pytest.approx(1) and len(set(particles.weight)) == 1
    again = seed_particles(SLICK, 10, 100, seed=5)
    assert np.array_equal(particles.lon, again.lon) and np.array_equal(particles.lat, again.lat)
    assert not np.array_equal(particles.lon, seed_particles(SLICK, 10, 100, seed=6).lon)
    more = seed_particles(SLICK, 20, 100, seed=5)  # existing members are unchanged
    assert np.array_equal(more.lon[:1000], particles.lon)


# Orchestration


def test_uniform_current_moves_the_origin_cloud_upstream(configure):
    result = backtrack(field_of(values=eastward), SLICK, WHEN, configure(still=True), seed=1)
    times = result.transport.times
    assert len(times) == 73 and times[0] == WHEN and times[-1] == WHEN - timedelta(hours=12)
    assert {(a - b).total_seconds() for a, b in zip(times, times[1:], strict=False)} == {600}
    for index in (0, 36, 72):
        expected = GEOD.fwd(72.0, 15.0, 270, 0.3 * index * 600)[0]
        assert result.transport.lon[index].mean() == pytest.approx(expected, abs=0.001)
    assert np.all(result.density.quality == Quality.NORMAL)
    fine = backtrack(field_of(values=eastward), SLICK, WHEN,
                     configure(transport={"integration_step_s": 300}), seed=1)
    assert len(fine.transport.times) == 145


def test_density_is_finite_nonnegative_and_normalized(configure):
    density = backtrack(field_of(), SLICK, WHEN, configure(), seed=1).density
    assert np.isfinite(density.density).all() and (density.density >= 0).all()
    np.testing.assert_allclose(density.density.sum(axis=(1, 2)), 1, atol=1e-6)
    np.testing.assert_allclose(density.surviving_fraction, 1)
    np.testing.assert_allclose(density.grid_fraction, 1)
    assert density.overflow_fraction.max() == 0


def test_repeatable_and_seeded(configure):
    config = configure()
    first = backtrack(field_of(), SLICK, WHEN, config, seed=9)
    again = backtrack(field_of(), SLICK, WHEN, config, seed=9)
    np.testing.assert_array_equal(first.density.density, again.density.density)
    assert build_artifacts(first, {}) == build_artifacts(again, {})  # byte for byte
    other = backtrack(field_of(), SLICK, WHEN, config, seed=10)
    assert not np.array_equal(first.density.density, other.density.density)


def test_preflight_and_stated_smoothing_are_required(configure):
    with pytest.raises(PreflightFailed):
        backtrack(field_of(hours=np.arange(-4.0, 1.01)), SLICK, WHEN, configure(), seed=1)
    with pytest.raises(ValueError, match="smoothing_m"):
        backtrack(field_of(), SLICK, WHEN, configure(density={"smoothing_m": None}), seed=1)


# Survival, overflow and the grid


@pytest.fixture
def run(configure):
    config = configure()
    return backtrack(field_of(), SLICK, WHEN, config, seed=1), config


def keeping(result, fractions) -> object:
    """The transport result with only a fraction of particles alive in chosen slices."""
    alive = result.transport.alive.copy()
    for index, fraction in fractions.items():
        alive[index, int(round(fraction * alive.shape[1])):] = False
    return replace(result.transport, alive=alive)


def test_survival_bands_and_invalid_slices(run):
    result, config = run
    grid = result.density.grid
    damaged = keeping(result, {1: 0.8, 2: 0.799, 3: 0.5, 4: 0.499, 5: 0.0})
    density = compute_density(damaged, grid, config)
    assert [Quality(q) for q in density.quality[:6]] == [
        Quality.NORMAL, Quality.NORMAL, Quality.DEGRADED, Quality.DEGRADED,
        Quality.INVALID, Quality.INVALID]
    np.testing.assert_allclose(density.surviving_fraction[:6], [1, 0.8, 0.799, 0.5, 0.499, 0])
    assert density.usable(4) is None and density.usable(5) is None
    assert np.isnan(density.density[4:6]).all()
    assert density.usable(3).sum() == pytest.approx(1)  # normalized, with the loss still recorded


def test_overflow_is_counted_never_dropped_silently(run):
    result, config = run
    full = result.density.grid
    east = math.ceil((0.0 - full.x0) / full.cell_m)  # a grid that keeps only the eastern half
    half = Grid(full.crs_proj4, full.cell_m, full.x0 + east * full.cell_m, full.y0,
                full.nx - east, full.ny)
    density = compute_density(result.transport, half, config)
    assert 0 < density.overflow_fraction[0] < 1
    np.testing.assert_allclose(density.grid_fraction + density.overflow_fraction,
                               density.surviving_fraction)
    assert density.quality[0] != Quality.NORMAL


def test_cell_edges_are_deterministic():
    grid = Grid("", 1000.0, 0.0, 0.0, 3, 2)
    column, row, inside = grid.cells(np.array([0.0, 1000.0, 2999.9, 3000.0, -0.1]),
                                     np.array([0.0, 999.9, 1999.9, 0.0, 0.0]))
    assert inside.tolist() == [True, True, True, False, False]
    assert column[:3].tolist() == [0, 1, 2] and row[:3].tolist() == [0, 0, 1]


def test_grid_is_aligned_and_covers_the_preflighted_domain(run):
    result, _ = run
    grid, domain = result.density.grid, result.preflight.required_domain
    assert grid.cell_m == 1000 and grid.x0 % 1000 == 0 and grid.y0 % 1000 == 0
    x, y = grid.transformer().transform(
        [domain.min_lon, domain.max_lon, domain.min_lon, domain.max_lon],
        [domain.min_lat, domain.min_lat, domain.max_lat, domain.max_lat])
    assert grid.cells(np.array(x), np.array(y))[2].all()


def test_smoothing_conserves_mass_and_is_off_unless_asked(run, configure):
    result, config = run
    grid = result.density.grid
    smoothed = compute_density(result.transport, grid,
                               configure(density={"smoothing_m": 1000}))
    np.testing.assert_allclose(smoothed.density.sum(axis=(1, 2)), 1, atol=1e-6)
    assert smoothed.density.max() < result.density.density.max()
    assert (smoothed.density[0] > 0).sum() > (result.density.density[0] > 0).sum()


# Mass regions


def hand_grid(cells) -> tuple[Grid, np.ndarray]:
    crs = "+proj=laea +lat_0=15 +lon_0=72 +ellps=WGS84 +units=m +type=crs"
    values = np.zeros((10, 10))
    for (row, column), mass in cells.items():
        values[row, column] = mass
    return Grid(crs, 1000.0, -5000.0, -5000.0, 10, 10), values


def test_mass_regions_report_mass_area_and_ties():
    grid, values = hand_grid({(0, 0): 0.4, (5, 5): 0.2, (5, 6): 0.2, (9, 9): 0.2})
    half, most = mass_region(grid, values, 0.5), mass_region(grid, values, 0.9)
    assert half.enclosed_mass == pytest.approx(1.0)  # three cells tie at the threshold
    one = mass_region(grid, values, 0.4)
    assert one.enclosed_mass == pytest.approx(0.4) and one.area_m2 == 1e6
    assert half.area_m2 == 4e6 and most.cells.sum() == 4


def test_mass_regions_nest_stay_disconnected_and_map_to_wgs84():
    grid, values = hand_grid(
        {(2, 2): 0.35, (2, 3): 0.25, (8, 8): 0.2, (7, 1): 0.12, (0, 9): 0.08})
    half, most = mass_region(grid, values, 0.5), mass_region(grid, values, 0.9)
    assert half.enclosed_mass == pytest.approx(0.6) and half.area_m2 == 2e6
    assert most.enclosed_mass == pytest.approx(0.92) and most.area_m2 == 4e6
    assert (most.cells | half.cells).sum() == most.cells.sum()  # nested
    assert most.geometry.covers(half.geometry.buffer(-1e-7))
    assert most.geometry.geom_type == "MultiPolygon" and len(most.geometry.geoms) == 3
    assert half.geometry.is_valid and most.geometry.is_valid
    area = abs(GEOD.geometry_area_perimeter(most.geometry)[0])
    assert area == pytest.approx(most.area_m2, rel=1e-3)
    x, y = grid.x_centres[2], grid.y_centres[2]
    lon, lat = grid.transformer().transform(x, y, direction="INVERSE")
    assert half.geometry.contains(shapely.Point(lon, lat))


def test_cells_touching_at_a_corner_give_valid_geometry():
    grid, values = hand_grid({(1, 1): 0.5, (2, 2): 0.5})
    region = mass_region(grid, values, 0.9)
    assert region.geometry.is_valid and region.area_m2 == 2e6


# Artifacts


def test_artifacts_round_trip_and_are_complete(configure, tmp_path):
    result = backtrack(field_of(), SLICK, WHEN, configure(), seed=2)
    files = build_artifacts(result, {"slick_sha256": "abc"})
    assert set(files) == {"origin_slices.nc", "particles.nc", "contours.geojson",
                          "summary.json", "manifest.json"}
    with xr.open_dataset(io.BytesIO(files["origin_slices.nc"]), engine="scipy") as data:
        assert data.sizes["time"] == 73 and data.attrs["cell_size_m"] == 1000
        assert "+proj=laea" in data.attrs["crs"] and data.attrs["seed"] == "2"
        assert data.attrs["config_sha256"] == result.config.sha256()
        np.testing.assert_allclose(data.density.sum(("y", "x")), 1, atol=1e-6)
        np.testing.assert_array_equal(data.density.values,
                                      result.density.density.astype("f4"))
        first = data.time.values[0].astype("datetime64[s]").astype(float)
        assert first == WHEN.timestamp()
    with xr.open_dataset(io.BytesIO(files["particles.nc"]), engine="scipy") as data:
        np.testing.assert_array_equal(data.lon.values, result.transport.lon)
    contours = json.loads(files["contours.geojson"])
    assert len(contours["features"]) == 2 * 73
    for feature in contours["features"][::20]:
        geometry = shape(feature["geometry"])
        assert geometry.is_valid and geometry.geom_type in ("Polygon", "MultiPolygon")
        assert feature["properties"]["enclosed_mass"] >= feature["properties"]["level"] - 1e-6
        assert 71 < geometry.centroid.x < 73 and 14 < geometry.centroid.y < 16
    assert "Not a probability" in contours["semantics"]
    summary = json.loads(files["summary.json"])
    assert summary["slices_by_quality"]["normal"] == 73 and summary["particles"] == 1000
    assert summary["provenance"] == {"slick_sha256": "abc"}
    manifest = {item["name"]: item for item in json.loads(files["manifest.json"])["files"]}
    assert all(manifest[n]["bytes"] == len(d) for n, d in files.items() if n != "manifest.json")

    write_directory(files, tmp_path / "run")
    assert {p.name for p in (tmp_path / "run").iterdir()} == set(files)
    with pytest.raises(FileExistsError):
        write_directory(files, tmp_path / "run")


def test_a_failed_write_leaves_nothing(tmp_path):
    with pytest.raises(TypeError):
        write_directory({"a": b"ok", "b": "not bytes"}, tmp_path / "run")
    assert list(tmp_path.iterdir()) == []


# Development fixtures (investigation inputs only)

DEVELOPMENT = sorted((REPO / "data" / "fixtures" / "dev").glob("*"))


@pytest.mark.skipif(not DEVELOPMENT, reason="repository fixtures not present")
@pytest.mark.parametrize("folder", DEVELOPMENT, ids=lambda f: f.name)
def test_development_fixture(configure, folder):
    feature = json.loads((folder / "slick.geojson").read_text())
    slick = shape(feature["geometry"])
    observed = datetime.fromisoformat(feature["properties"]["observed_at"])
    field = NetcdfForcingProvider((folder / "forcing.nc").read_bytes()).field
    try:
        result = backtrack(field, slick, observed, configure(), seed=1)
    except PreflightFailed as error:
        assert {f.code for f in error.report.failures} <= {
            "TIME_COVERAGE", "SPATIAL_COVERAGE", "MISSING_DATA"}
        return
    density = result.density
    valid = density.quality != Quality.INVALID
    assert np.isfinite(density.density[valid]).all() and (density.density[valid] >= 0).all()
    np.testing.assert_allclose(density.density[valid].sum(axis=(1, 2)), 1, atol=1e-6)
    np.testing.assert_allclose(density.grid_fraction + density.overflow_fraction,
                               density.surviving_fraction, atol=1e-12)
    for regions in result.regions:
        if regions:
            half, most = regions
            assert (half.cells & ~most.cells).sum() == 0
            assert half.geometry.is_valid and most.geometry.is_valid
