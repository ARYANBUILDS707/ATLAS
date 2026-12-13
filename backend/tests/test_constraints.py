"""Database-level integrity. Every test is rolled back."""

from datetime import timedelta, timezone

import factories as make
import pytest
from atlas_science.config import ScientificConfig
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from atlas_api.models import AisPoint, AuditEvent, Candidate, Job, Run

pytestmark = pytest.mark.integration

POINT = "SRID=4326;POINT(72 15)"


def rejected(db, action, constraint: str) -> None:
    """The action fails for the stated reason and leaves the session usable."""
    with pytest.raises(DBAPIError) as error, db.begin_nested():
        action()
        db.flush()
    assert constraint in str(error.value.orig)


def ais(db, owner, source, **values) -> AisPoint:
    values = {"case_id": owner.id, "asset_id": source.id, "vessel_id": "0012345",
              "observed_at": make.WHEN, "position": POINT, "source_id": "s",
              "status": "accepted", **values}
    return make.add(db, AisPoint(**values))


def candidate(db, run, **values) -> Candidate:
    values = {"case_id": run.case_id, "run_id": run.id, "kind": "vessel", "vessel_id": "v", **values}
    return make.add(db, Candidate(**values))


def test_cross_case_references_are_rejected(db):
    first, second = make.case(db), make.case(db)
    asset, slick = make.asset(db, first), make.slick(db, first)
    run = make.run(db, first, slick)
    rejected(db, lambda: make.slick(db, second, asset), "fk_slicks_case_id_asset_id")
    rejected(db, lambda: ais(db, second, asset), "fk_ais_points_case_id_asset_id")
    rejected(db, lambda: make.run(db, second, slick), "fk_runs_case_id_slick_id")
    rejected(db, lambda: candidate(db, run, case_id=second.id), "fk_candidates_case_id_run_id")
    for column, target, name in (("run_id", run, "run_id"), ("slick_id", slick, "slick_id")):
        event = {"case_id": second.id, "event_type": "x", column: target.id}
        rejected(db, lambda event=event: make.add(db, AuditEvent(**event)),
                 f"fk_audit_events_case_id_{name}")


def test_case_with_records_cannot_be_deleted(db):
    owner = make.case(db)
    make.asset(db, owner)
    rejected(db, lambda: db.delete(owner), "fk_assets_case_id")


@pytest.mark.parametrize(
    ("wkt", "constraint"),
    [
        ("LINESTRING(72 15, 73 16)", "ck_slicks_geometry"),
        ("POLYGON((0 0, 1 1, 1 0, 0 1, 0 0))", "ck_slicks_geometry_valid"),
        ("POLYGON((0 0, 1 1, 2 2, 0 0))", "ck_slicks_geometry_valid"),
        ("POLYGON((179 0, 181 0, 181 1, 179 0))", "ck_slicks_geometry_wgs84"),
    ],
)
def test_invalid_slick_geometry_is_rejected(db, wkt, constraint):
    owner = make.case(db)
    rejected(db, lambda: make.slick(db, owner, geometry=f"SRID=4326;{wkt}"), constraint)


def test_multipolygon_accepted_and_wrong_srid_rejected(db):
    owner = make.case(db)
    multi = "SRID=4326;MULTIPOLYGON(((0 0, 1 0, 1 1, 0 0)), ((2 2, 3 2, 3 3, 2 2)))"
    slick = make.slick(db, owner, geometry=multi)
    srid = db.execute(text("SELECT ST_SRID(geometry) FROM slicks WHERE id = :id"), {"id": slick.id})
    assert srid.scalar_one() == 4326
    wrong = "SRID=3857;POLYGON((0 0, 1 0, 1 1, 0 0))"
    rejected(db, lambda: make.slick(db, owner, version=2, geometry=wrong), "SRID")


def test_review_state_is_consistent(db):
    owner = make.case(db)
    slick = make.slick(db, owner)
    db.refresh(slick)
    assert slick.review_status == "pending" and slick.reviewed_at is None
    rejected(db, lambda: setattr(slick, "review_status", "accepted"), "ck_slicks_review_time")


def test_ais_conflicts_are_kept_and_never_overwritten(db):
    owner = make.case(db)
    source = make.asset(db, owner, kind="ais_csv")
    original = ais(db, owner, source)
    moved = "SRID=4326;POINT(73 16)"
    rejected(db, lambda: ais(db, owner, source, position=moved), "uq_ais_points_accepted")
    ais(db, owner, source, position=moved, status="quarantined", quarantine_reason="conflict")
    ais(db, owner, source, status="duplicate")
    ais(db, owner, source, position=None, status="quarantined", quarantine_reason="bad position",
        raw_record={"lat": 999})
    assert len(list(db.scalars(select(AisPoint).where(AisPoint.case_id == owner.id)))) == 4

    for column, value in (("position", moved), ("vessel_id", "other"), ("sog_knots", 3.0)):
        rejected(db, lambda c=column, v=value: setattr(original, c, v), "cannot be overwritten")
        db.refresh(original)
    rejected(db, lambda: db.execute(delete(AisPoint).where(AisPoint.id == original.id)),
             "cannot be overwritten or deleted")
    original.status, original.quarantine_reason = "quarantined", "later found to conflict"
    db.flush()  # the label may change; the observation may not


def test_quarantine_relabels_without_touching_the_observation(db):
    owner = make.case(db)
    source = make.asset(db, owner, kind="ais_csv")
    original = ais(db, owner, source, sog_knots=4.5, cog_degrees=90.0, raw_record={"row": 7})
    observation = text(
        "SELECT case_id, asset_id, vessel_id, observed_at, ST_AsEWKB(position), sog_knots,"
        " cog_degrees, source_id, raw_record, created_at FROM ais_points WHERE id = :id"
    )
    before = db.execute(observation, {"id": original.id}).one()

    # Plain SQL, as any database client would issue it.
    db.execute(
        text("UPDATE ais_points SET status = 'quarantined', quarantine_reason = :why"
             " WHERE id = :id"),
        {"why": "wrong import", "id": original.id},
    )

    assert db.execute(observation, {"id": original.id}).one() == before
    db.refresh(original)
    assert (original.status, original.quarantine_reason) == ("quarantined", "wrong import")
    corrected = ais(db, owner, source, position="SRID=4326;POINT(73 16)")  # same vessel and time
    accepted = db.scalars(
        select(AisPoint.id).where(AisPoint.case_id == owner.id, AisPoint.status == "accepted")
    ).all()
    assert accepted == [corrected.id]


def test_ais_value_checks(db):
    owner = make.case(db)
    source = make.asset(db, owner, kind="ais_csv")
    rejected(db, lambda: ais(db, owner, source, position=None), "ck_ais_points_accepted_position")
    rejected(db, lambda: ais(db, owner, source, sog_knots=float("nan")), "ck_ais_points_sog")
    rejected(db, lambda: ais(db, owner, source, cog_degrees=360), "ck_ais_points_cog")
    point = ais(db, owner, source)
    db.refresh(point)
    assert point.vessel_id == "0012345"  # leading zeros survive
    assert point.sog_knots is None


def test_utc_round_trip(db):
    ist = timezone(timedelta(hours=5, minutes=30))
    owner = make.case(db, observation_time=make.WHEN.astimezone(ist))
    db.expire(owner)
    assert owner.observation_time == make.WHEN
    assert owner.observation_time.utcoffset() == timedelta(0)


def test_null_evidence_is_distinct_from_zero(db):
    run = make.run(db, make.case(db))
    unavailable = candidate(db, run, vessel_id="a")
    zero = candidate(db, run, vessel_id="b", peak_fit=0.0, support_fit=0.0, preliminary_score=0.0)
    db.expire_all()
    assert unavailable.preliminary_score is None and zero.preliminary_score == 0.0
    assert zero.forward_median_iou is None and zero.final_score is None  # R0 never stands in for R
    found = db.scalars(select(Candidate).where(Candidate.preliminary_score.is_(None))).all()
    assert [row.id for row in found] == [unavailable.id]


def test_score_constraints(db):
    run = make.run(db, make.case(db))
    rejected(db, lambda: candidate(db, run, preliminary_score=0.5, final_score=0.5),
             "ck_candidates_final_needs_both")
    rejected(db, lambda: candidate(db, run, peak_fit=1.1), "ck_candidates_peak_fit_fraction")
    rejected(db, lambda: candidate(db, run, peak_fit=float("nan")), "ck_candidates_peak_fit")
    rejected(db, lambda: candidate(db, run, installation_ref="p"), "ck_candidates_identity")
    candidate(db, run, preliminary_score=0.5, forward_median_iou=0.0, final_score=0.3)
    rejected(db, lambda: candidate(db, run), "uq_candidates_run_vessel")


def test_uncomputed_decision_is_not_unknown_source(db):
    run = make.run(db, make.case(db))
    make.add(db, Job(run_id=run.id, state="FAILED", error_code="interrupted"))
    db.refresh(run)
    assert run.decision_state is None and run.reason_codes == [] and run.decided_at is None
    rejected(db, lambda: setattr(run, "decision_state", "UNKNOWN_SOURCE"), "ck_runs_")
    db.refresh(run)

    def decide_without_reason():
        run.decision_state, run.decided_at = "UNKNOWN_SOURCE", make.WHEN

    rejected(db, decide_without_reason, "ck_runs_reasons_match_decision")


def test_computed_decision_with_reason_is_stored(db):
    run = make.run(db, make.case(db))
    run.decision_state, run.decided_at = "UNKNOWN_SOURCE", make.WHEN
    run.reason_codes = ["INSUFFICIENT_EVIDENCE"]
    db.flush()
    db.refresh(run)
    assert (run.decision_state, run.reason_codes) == ("UNKNOWN_SOURCE", ["INSUFFICIENT_EVIDENCE"])


def test_config_snapshot_is_immutable_and_hash_survives_storage(db, config_data):
    config = ScientificConfig.model_validate(config_data)
    run = make.run(db, make.case(db), config=config.model_dump(mode="json"),
                   config_hash=config.sha256())
    db.expire(run)
    assert ScientificConfig.model_validate(run.config).sha256() == run.config_hash

    for column, value in (("config", {"changed": 1}), ("config_hash", "c" * 64), ("seed", 2),
                          ("input_snapshot", {"changed": 1})):
        rejected(db, lambda c=column, v=value: setattr(run, c, v), "immutable")
        db.refresh(run)
    rejected(db, lambda: db.execute(delete(Run).where(Run.id == run.id)), "immutable")


def test_audit_events_are_append_only(db):
    owner = make.case(db)
    event = make.add(db, AuditEvent(case_id=owner.id, event_type="x"))
    rejected(db, lambda: setattr(event, "event_type", "y"), "cannot be changed")
    db.refresh(event)
    rejected(db, lambda: db.delete(event), "cannot be changed")


def test_one_active_job_per_run_and_failures_need_a_reason(db):
    run = make.run(db, make.case(db))
    make.add(db, Job(run_id=run.id))
    rejected(db, lambda: make.add(db, Job(run_id=run.id)), "uq_jobs_active_run")
    rejected(db, lambda: make.add(db, Job(run_id=run.id, state="FAILED")), "ck_jobs_failure_reason")
    make.add(db, Job(run_id=run.id, state="FAILED", error_code="interrupted"))


def test_asset_constraints(db):
    owner = make.case(db)
    first = make.asset(db, owner)
    rejected(db, lambda: make.asset(db, owner, sha256=first.sha256), "uq_assets_case_id_kind_sha256")
    rejected(db, lambda: make.asset(db, owner, kind="truth_json"), "ck_assets_kind")
    rejected(db, lambda: make.asset(db, owner, sha256="Z" * 64), "ck_assets_sha256_hex")
    for key in ("/etc/passwd", "a/../b", "a\\b"):
        rejected(db, lambda k=key: make.asset(db, owner, storage_key=k), "storage_key_relative")


def test_integrity_errors_are_integrity_errors(db):
    owner = make.case(db)
    make.asset(db, owner)
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(text("DELETE FROM cases WHERE id = :id"), {"id": owner.id})
