"""Schemas, job rules and artifact keys. No database."""

import uuid
from itertools import product

import pytest
from pydantic import ValidationError

from atlas_api.jobs import InvalidTransition, JobState, check_transition
from atlas_api.models import AssetKind
from atlas_api.schemas.records import (
    AisObservation,
    CandidateEvidence,
    RunMetadata,
    SlickObservation,
    SlickReview,
)
from atlas_api.storage import asset_key, run_artifact_key, validate_key

ALLOWED = {
    ("QUEUED", "RUNNING"), ("QUEUED", "CANCELLED"), ("QUEUED", "FAILED"),
    ("RUNNING", "SUCCEEDED"), ("RUNNING", "FAILED"), ("RUNNING", "CANCELLED"),
}
AIS = {"vessel_id": "0001", "observed_at": "2026-01-01T00:00:00Z",
       "position": {"lon": 72, "lat": 15}, "source_id": "s"}
RING = [[0, 0], [1, 0], [1, 1], [0, 0]]


@pytest.mark.parametrize(("current", "new"), list(product(JobState, JobState)))
def test_every_job_transition(current, new):
    if (current.value, new.value) in ALLOWED:
        check_transition(current, new, error_code="interrupted")
    else:
        with pytest.raises(InvalidTransition):
            check_transition(current, new, error_code="interrupted")


@pytest.mark.parametrize("current", [JobState.QUEUED, JobState.RUNNING])
def test_failure_needs_a_structured_reason(current):
    with pytest.raises(InvalidTransition):
        check_transition(current, JobState.FAILED)


@pytest.mark.parametrize(
    "change",
    [{"vessel_id": 1}, {"vessel_id": " "}, {"observed_at": "2026-01-01T00:00:00"},
     {"position": {"lon": 181, "lat": 0}}, {"position": {"lon": float("nan"), "lat": 0}},
     {"sog_knots": -1}, {"cog_degrees": 360}],
)
def test_invalid_ais_observation(change):
    with pytest.raises(ValidationError):
        AisObservation.model_validate({**AIS, **change})


def test_unavailable_speed_stays_null():
    assert AisObservation.model_validate(AIS).model_dump()["sog_knots"] is None


@pytest.mark.parametrize(
    "geometry",
    [{"type": "Point", "coordinates": [0, 0]},
     {"type": "Polygon", "coordinates": []},
     {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]},  # not closed
     {"type": "Polygon", "coordinates": [[[0, 0], [200, 0], [1, 1], [0, 0]]]}],
)
def test_invalid_slick_geometry(geometry):
    with pytest.raises(ValidationError):
        SlickObservation(geometry=geometry, observed_at="2026-01-01T00:00:00Z", source="s")


def test_slick_contract_accepts_both_polygon_types():
    for geometry in ({"type": "Polygon", "coordinates": [RING]},
                     {"type": "MultiPolygon", "coordinates": [[RING]]}):
        SlickObservation(geometry=geometry, observed_at="2026-01-01T00:00:00Z", source="s")
    with pytest.raises(ValidationError):
        SlickReview(decision="pending")


def test_pending_run_serializes_decision_as_null(config_data):
    run = RunMetadata(
        id=uuid.uuid4(), case_id=uuid.uuid4(), slick_id=uuid.uuid4(), config=config_data,
        config_hash="a" * 64, input_hash="b" * 64, seed=1, code_commit=None, decision=None,
        created_at="2026-01-01T00:00:00Z",
    )
    assert run.model_dump(mode="json")["decision"] is None


def test_candidate_scores_have_no_defaults():
    with pytest.raises(ValidationError) as error:
        CandidateEvidence(id=uuid.uuid4(), run_id=uuid.uuid4(), kind="vessel")
    missing = {item["loc"][0] for item in error.value.errors()}
    assert {"preliminary_score", "final_score"} <= missing


@pytest.mark.parametrize(
    "key",
    ["/etc/passwd", "../x", "a/../b", "a//b", "a/.hidden", "a\\b", "C:/x", "", "a/b/", "a b",
     "a/%2e%2e/b", "x" * 600],
)
def test_unsafe_keys_rejected(key):
    with pytest.raises(ValueError):
        validate_key(key)


def test_keys_are_built_from_ids_and_fixed_names():
    case_id, other = uuid.uuid4(), uuid.uuid4()
    assert asset_key(case_id, other, AssetKind.AIS) == f"cases/{case_id}/assets/{other}/ais.csv"
    assert run_artifact_key(case_id, other, "summary.json").endswith("/summary.json")
    with pytest.raises(ValueError):
        run_artifact_key(case_id, other, "../../escape")
