"""AIS behaviour context (D127) on a hand-built track."""

import pytest

from atlas_science.vessel_behaviour import behaviour


def test_context_from_recorded_positions_and_origin_area():
    # Due north at the equator: 0.01 deg latitude (about 1105.4 m) every 6 minutes = about 5.97 kn,
    # then a 40-minute gap.
    times = ["2026-01-01T00:00:00Z", "2026-01-01T00:06:00Z", "2026-01-01T00:12:00Z",
             "2026-01-01T00:52:00Z"]
    coords = [[0.0, 0.0], [0.0, 0.01], [0.0, 0.02], [0.0, 0.03]]
    samples = [{"time": "2026-01-01T00:10:00Z", "lon": 0.0, "lat": 0.0167, "status": "INTERPOLATED"},
               {"time": "2026-01-01T00:20:00Z", "lon": 0.0, "lat": 0.022, "status": "INTERPOLATED"},
               {"time": "2026-01-01T00:30:00Z", "lon": None, "lat": None, "status": "UNAVAILABLE",
                "unavailable": "GAP"}]
    square = {"type": "Polygon", "coordinates": [[[-0.01, 0.02], [0.01, 0.02], [0.01, 0.03],
                                                  [-0.01, 0.03], [-0.01, 0.02]]]}
    regions = {"2026-01-01T00:10:00Z": square, "2026-01-01T00:20:00Z": square}
    b = behaviour(times, coords, samples, regions, "2026-01-01T01:00:00Z")
    assert b["reports"] == 4 and b["gaps_over_30_minutes"] == 1
    assert b["max_report_gap_minutes"] == pytest.approx(40.0)
    assert b["derived_speed_knots"]["max"] == pytest.approx(5.97, abs=0.05)
    assert b["course_changes_over_30_degrees"] == 0
    assert b["closest_approach_to_origin_area"]["distance_m"] == 0
    assert b["closest_approach_to_origin_area"]["time"] == "2026-01-01T00:20:00Z"
    assert b["hours_before_observation_at_closest_approach"] == pytest.approx(0.67, abs=0.01)
    assert b["samples_inside_origin_area"] == 1 and b["unavailable_samples"] == 1
    assert "not available" in b["vessel_type"]


def test_no_reports_gives_explicit_empty_context():
    b = behaviour([], [], [], {}, "2026-01-01T01:00:00Z")
    assert b["reports"] == 0 and b["closest_approach_to_origin_area"] is None
    assert b["derived_speed_knots"] is None
