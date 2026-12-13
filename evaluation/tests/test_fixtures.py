"""Properties of the committed fixtures. Evaluator-side: these tests read ground truth."""

from datetime import datetime

import numpy as np

from atlas_evaluation.geo import KNOT_MS, distance_m

VELOCITY = ("u_current", "v_current", "u_wind", "v_wind")


def of(fixtures, family, variant=None):
    found = [f for f in fixtures
             if f.truth["family"] == family and f.truth["variant"] == (variant or f.truth["variant"])]
    assert found, (family, variant)
    return found


def test_utc_and_coordinates(fixtures):
    for f in fixtures:
        stamps = [f.case["observation_time"], f.slick["properties"]["observed_at"]]
        stamps += [row["timestamp"] for row in f.ais]
        assert all(s.endswith("Z") for s in stamps)
        assert datetime.fromisoformat(stamps[0]).utcoffset().total_seconds() == 0
        assert f.slick["properties"]["observed_at"] == f.case["observation_time"]
        box = f.case["bounding_box"]
        for row in f.ais:
            assert -180 <= float(row["lon"]) <= 180 and -90 <= float(row["lat"]) <= 90
            assert f.when(row["timestamp"]) <= 0
        assert box["min_lon"] < f.geometry.bounds[0] < f.geometry.bounds[2] < box["max_lon"]
        assert box["min_lat"] < f.geometry.bounds[1] < f.geometry.bounds[3] < box["max_lat"]


def test_netcdf_schema_units_and_masks(fixtures):
    for f in fixtures:
        data = f.forcing
        assert set(data.data_vars) == {*VELOCITY, "water_mask", "valid_mask"}
        for axis in ("time", "lat", "lon"):
            assert np.all(np.diff(data[axis].values).astype(float) > 0)
        assert data.attrs["time_zone"] == "UTC"
        assert data.water_mask.dims == ("lat", "lon") and bool((data.water_mask == 1).all())
        for name in VELOCITY:
            assert data[name].dims == ("time", "lat", "lon") and data[name].attrs["units"] == "m/s"
            missing = np.isnan(data[name].values)
            assert np.array_equal(missing, data.valid_mask.values == 0)
            assert np.nanmax(np.abs(data[name].values)) < (2 if "current" in name else 20)


def test_slick_is_a_valid_polygon_labelled_synthetic(fixtures):
    for f in fixtures:
        assert f.geometry.geom_type in ("Polygon", "MultiPolygon")
        assert f.geometry.is_valid and f.geometry.area > 0
        assert "synthetic" in f.slick["properties"]["source"]
        assert f.slick["properties"]["data_mode"] == f.case["data_mode"] == "synthetic"


def test_ais_reports_are_consistent_with_their_speed(fixtures):
    for f in fixtures:
        keys = [(r["timestamp"], r["vessel_id"]) for r in f.ais]
        assert keys == sorted(keys) and len(set(keys)) == len(keys)
        assert all(r["vessel_id"].startswith("SYN") and r["source_id"] == "synthetic-ais/1"
                   for r in f.ais)
        for vessel in {r["vessel_id"] for r in f.ais}:
            rows = [r for r in f.ais if r["vessel_id"] == vessel]
            t, lon, lat = (np.array(v) for v in f.track(vessel))
            step = np.diff(t)
            speed = distance_m(lon[:-1], lat[:-1], lon[1:], lat[1:]) / step / KNOT_MS
            assert np.all(step > 0) and np.all(speed < 40)
            sog = np.array([float(r["sog_knots"]) if r["sog_knots"] else np.nan for r in rows])
            close = (step <= 360) & ~np.isnan(sog[1:])
            assert np.all(np.abs(speed[close] - sog[1:][close]) < 1.5), (f.folder.name, vessel)


def test_full_coverage_outside_the_invalid_family(fixtures):
    for f in fixtures:
        if f.truth["family"] == "F05":
            continue
        times = f.forcing.time.values.astype("datetime64[s]").astype(float)
        observed = datetime.fromisoformat(f.case["observation_time"]).timestamp()
        assert times[0] <= observed - 13 * 3600 and times[-1] >= observed
        assert f.geometry.bounds[0] - float(f.forcing.lon[0]) > 0.9
        assert float(f.forcing.lon[-1]) - f.geometry.bounds[2] > 0.9
        assert not np.isnan(f.forcing.u_current.values).any()


def test_missing_forcing_variants(fixtures):
    for f in of(fixtures, "F05", "a"):
        observed = datetime.fromisoformat(f.case["observation_time"]).timestamp()
        first = f.forcing.time.values[0].astype("datetime64[s]").astype(float)
        assert first > observed - f.case["horizon_hours"] * 3600
    for f in of(fixtures, "F05", "b"):
        half_width_m = (float(f.forcing.lon[-1]) - float(f.forcing.lon[0])) / 2 * 107_000
        assert half_width_m < 0.5 * f.case["horizon_hours"] * 3600  # even at 0.5 m/s
    for f in of(fixtures, "F05", "c"):
        centre = f.geometry.centroid
        near = f.forcing.valid_mask.sel(lon=centre.x, lat=centre.y, method="nearest")
        assert int(near.max()) == 0


def test_source_absent_from_ais(fixtures):
    for f in of(fixtures, "F03"):
        source = f.truth["source"]
        assert source["type"] == "vessel" and not source["reported_in_ais"]
        assert source["vessel_id"] not in {r["vessel_id"] for r in f.ais}


def approach(f, vessel_id, times):
    """Distance from the release point at the given times, interpolating this vessel's reports."""
    t, lon, lat = f.track(vessel_id)
    release = f.truth["release"]
    return distance_m(np.interp(times, t, lon), np.interp(times, t, lat),
                      release["lon"], release["lat"])


def test_wrong_time_vessel_crosses_the_release_point_at_another_time(fixtures):
    for f in fixtures:
        if f.truth["release"] is None:
            continue
        start, end = f.when(f.truth["release"]["start"]), f.when(f.truth["release"]["end"])
        for vessel in f.truth["source"]["wrong_time_vessels"]:
            times = f.track(vessel)[0]
            grid = np.arange(times[0], times[-1], 30.0)
            distance = approach(f, vessel, grid)
            closest = grid[np.argmin(distance)]
            assert distance.min() < 1500 and abs(closest - start) >= 1.8 * 3600
            assert approach(f, vessel, np.arange(start, end + 1, 60.0)).min() > 5000


def test_every_variable_case_has_a_competitor_near_the_release(fixtures):
    for f in fixtures:
        if f.truth["family"] == "F01" or f.truth["release"] is None:
            continue
        start = f.when(f.truth["release"]["start"])
        (vessel,) = f.truth["source"]["near_miss_vessels"]
        times = f.track(vessel)[0]
        window = np.arange(max(times[0], start - 900), start + 901, 60.0)
        assert approach(f, vessel, window).min() < 12500


def test_wrong_time_crossing_does_not_pinpoint_the_release(fixtures):
    closest = []
    for f in fixtures:
        if f.truth["release"] is None:
            continue
        for vessel in f.truth["source"]["wrong_time_vessels"]:
            times = f.track(vessel)[0]
            closest.append(approach(f, vessel, np.arange(times[0], times[-1], 10.0)).min())
    assert np.median(closest) > 200


def test_gap_case_silences_the_true_source_at_release(fixtures):
    for f in of(fixtures, "F04"):
        times = np.array(f.track(f.truth["source"]["vessel_id"])[0])
        start = f.when(f.truth["release"]["start"])
        before, after = times[times < start].max(), times[times > start].min()
        assert after - before > 30 * 60


def test_reported_sources_were_at_the_release_point(fixtures):
    for family in ("F01", "F02", "F06"):
        for f in of(fixtures, family):
            start = f.when(f.truth["release"]["start"])
            assert approach(f, f.truth["source"]["vessel_id"], [start])[0] < 500


def test_similar_vessels_travel_together(fixtures):
    for f in of(fixtures, "F06"):
        start = f.when(f.truth["release"]["start"])
        companions = f.truth["source"]["companions"]
        assert len(companions) == 2
        for vessel in companions:
            assert approach(f, vessel, [start])[0] < 900


def test_non_vessel_and_lookalike(fixtures):
    for f in of(fixtures, "F07", "a"):
        assert f.truth["source"]["type"] == "seep" and f.truth["source"]["vessel_id"] is None
        start, end = (f.when(f.truth["release"][k]) for k in ("start", "end"))
        for vessel in {r["vessel_id"] for r in f.ais}:
            assert approach(f, vessel, np.arange(start, end + 1, 120.0)).min() > 4500
    for f in of(fixtures, "F07", "b"):
        assert f.truth["release"] is None and f.truth["reference_trajectory"] == []
