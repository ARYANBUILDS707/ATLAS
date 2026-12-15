"""The scorer on hand-built truth and predictions: ties, abstention, leads and region checks."""

from atlas_evaluation.score import aggregate, origin, rank_of, score_case, time_error_minutes

TRUTH = {
    "family": "F02", "variant": None, "expected": {"states": None},
    "source": {"type": "vessel", "vessel_id": "A", "reported_in_ais": True},
    "release": {"lon": 70.0, "lat": 15.0, "moving": False,
                "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:00:00Z"},
    "source_track": [],
}
SQUARE = {"type": "Polygon", "coordinates": [[
    [69.9, 14.9], [70.1, 14.9], [70.1, 15.1], [69.9, 15.1], [69.9, 14.9]]]}


def prediction(**changes) -> dict:
    return {
        "case": "c", "state": "SUCCEEDED", "seconds": 2.0, "supported": [],
        "decision": {"state": "AMBIGUOUS"},
        "rankings": {"ATLAS": {"A": [1, 0.5], "B": [1, 0.5]}, "B1": {}},
        "candidates": [{"vessel_id": "A", "peak_time": "2026-01-01T00:20:00Z"}],
        "peaks": [{"time": "2026-01-01T00:00:00Z", "lon": 70.0, "lat": 15.0}],
        "contours": [{"geometry": SQUARE, "properties": {
            "time": "2026-01-01T00:00:00Z", "level": 0.9, "area_m2": 4e8}}],
    } | changes


def test_ties_count_against_the_source():
    assert rank_of({"A": [1, 0.5], "B": [1, 0.5]}, "A") == 2
    assert rank_of({"B": [1, 0.5]}, "A") is None


def test_origin_and_time_errors():
    result = origin(prediction(), TRUTH)
    assert result["error_km"] < 1e-6 and result["inside_90"] and result["area_90_km2"] == 400
    assert time_error_minutes(prediction(), TRUTH, "A") == 20
    assert time_error_minutes(prediction(), TRUTH, "Z") is None


def test_rates_carry_their_counts_and_a_wrong_lead_is_false():
    absent = TRUTH | {"family": "F03", "expected": {"states": ["UNKNOWN_SOURCE"]},
                      "source": {"type": "vessel", "vessel_id": "Z", "reported_in_ais": False}}
    rows = [
        score_case(prediction(supported=["A"], decision={"state": "SUPPORTED_LEADS"}), TRUTH),
        score_case(prediction(case="d", supported=["B"],
                              decision={"state": "SUPPORTED_LEADS"}), absent),
        score_case({"case": "e", "state": "BLOCKED"}, TRUTH),
    ]
    total = aggregate(rows)
    assert total["source_present_eligible"] == 1  # the absent and the blocked case are not
    assert total["ranking"]["ATLAS"]["recall_at_1"] == {"count": 0, "of": 1, "rate": 0.0}
    assert total["ranking"]["B1"]["source_not_ranked"] == 1
    assert total["correct_supported_lead"] == {"count": 1, "of": 1, "rate": 1.0}
    assert total["false_supported_lead"] == {"count": 1, "of": 3, "rate": 1 / 3}
    assert total["expected_state_met"] == {"count": 0, "of": 1, "rate": 0.0}
