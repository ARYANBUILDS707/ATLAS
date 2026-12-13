"""Preliminary ranking of a stored run's AIS evidence.

Runs in the calling process; no job or endpoint yet (M3.4). The run keeps no decision unless forward
testing could not change it, which only ever yields UNKNOWN_SOURCE; that decision is then immutable.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime

from atlas_science.artifacts import build_ranking_artifact, read_origin_slices
from atlas_science.config import ScientificConfig
from atlas_science.decision import decide
from atlas_science.matching import VesselEvidence
from atlas_science.ranking import PEAK_ONLY, PreliminaryStatus, preliminary_ranking
from pydantic import ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import AuditEvent, Candidate, CandidateKind, Run
from atlas_api.services.eligibility import require_eligible_slick
from atlas_api.storage import LocalArtifactStore, run_artifact_key


def _conflict(message: str) -> Rejected:
    return Rejected(409, "conflict", message)


def _run(session: Session, case_id, run_id, lock: bool = False) -> Run:
    query = select(Run).where(Run.case_id == case_id, Run.id == run_id)
    run = session.scalar(query.with_for_update() if lock else query)
    if run is None or (run.summary or {}).get("kind") != "backtrack":
        raise NotFound("backtrack run")
    if "correlation" not in run.summary:
        raise _conflict("AIS evidence is required before ranking")
    if "ranking" in run.summary:
        raise _conflict("this run is already ranked")
    return run


def _verified(store: LocalArtifactStore, case_id, run_id, name: str, expected: str) -> bytes:
    content = store.read(run_artifact_key(case_id, run_id, name))
    if hashlib.sha256(content).hexdigest() != expected:
        raise _conflict(f"the stored {name} does not match its checksum")
    return content


def _candidates(ranking, vessels, case_id, run_id) -> list[Candidate]:
    evidence = {v.vessel_id: v for v in vessels}
    rows = []
    for rank, score in enumerate(ranking.scores, start=1):
        vessel = evidence[score.vessel_id]
        variants = {
            variant.name: next(
                s.preliminary_score if variant.name != PEAK_ONLY else s.peak_fit
                for s in variant.scores if s.vessel_id == score.vessel_id
            )
            for variant in ranking.variants
        }
        rows.append(Candidate(
            case_id=case_id,
            run_id=run_id,
            kind=CandidateKind.VESSEL,
            vessel_id=score.vessel_id,
            peak_fit=score.peak_fit,
            support_fit=score.support_fit,
            preliminary_score=score.preliminary_score,
            peak_time=score.peak_time,
            local_coverage=score.local_coverage,
            global_coverage=vessel.coverage.global_coverage,
            eligible_bins=vessel.coverage.eligible_bins,
            total_bins=vessel.coverage.total_bins,
            # forward_median_iou, final_score and forward_metrics stay NULL until tested.
            fit_series=[[s.time.strftime("%Y-%m-%dT%H:%M:%SZ"), s.fit] for s in vessel.samples],
            anomalies=[a.model_dump(mode="json") for a in vessel.anomalies],
            evidence={
                "selection": ranking.selection[score.vessel_id].value,
                "exclusions": [e.value for e in score.exclusions],
                "order": rank,
                "isolated": score.isolated,
                "support_bins": score.support_bins,
                "window_bins": score.window_bins,
                "missing_fraction": score.missing_fraction,
                "min_support_survival": score.min_support_survival,
                "support_reports": list(score.support_evidence),
                "variant_scores": variants,
            },
        ))
    return rows


def rank_stored_run(
    engine: Engine, store: LocalArtifactStore, case_id: uuid.UUID, run_id: uuid.UUID
) -> PreliminaryStatus:
    with Session(engine) as session, session.begin():
        run = _run(session, case_id, run_id)
        slick_id, summary = run.slick_id, run.summary
        try:
            config = ScientificConfig.model_validate(run.config)
        except ValidationError:
            raise _conflict("the run uses an older configuration version") from None
    require_eligible_slick(engine, case_id, slick_id)

    hashes = {
        "origin_slices.nc": summary["artifacts"]["origin_slices.nc"]["sha256"],
        "ais_evidence.json": summary["correlation"]["artifacts"]["ais_evidence.json"]["sha256"],
    }
    times, density = read_origin_slices(
        _verified(store, case_id, run_id, "origin_slices.nc", hashes["origin_slices.nc"]))
    document = json.loads(
        _verified(store, case_id, run_id, "ais_evidence.json", hashes["ais_evidence.json"]))
    vessels = [VesselEvidence.model_validate(item) for item in document["vessels"]]

    ranking = preliminary_ranking(vessels, times, density, config)
    outcome = decide(ranking, None, config)
    # Without forward evidence only an abstention that testing cannot change is published.
    published_decision = (
        None if ranking.status == PreliminaryStatus.AWAITING_FORWARD_TEST else outcome)
    content = build_ranking_artifact(ranking, published_decision, config, {
        "case_id": str(case_id),
        "run_id": str(run_id),
        "input_sha256": hashes,
    })

    key = run_artifact_key(case_id, run_id, "ranking.json")
    published = False
    try:
        with Session(engine) as session, session.begin():
            run = _run(session, case_id, run_id, lock=True)
            store.publish(key, content)
            published = True
            session.add_all(_candidates(ranking, vessels, case_id, run_id))
            run.summary = {**run.summary, "ranking": {
                "status": ranking.status.value,
                "artifacts": {"ranking.json": {
                    "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}},
                "shortlist": list(ranking.shortlist),
                "plausible_untested": list(ranking.plausible_untested),
                "rank_flip": ranking.rank_flip,
                "eligibility_instability": ranking.eligibility_instability,
            }}
            run.quality = {**(run.quality or {}), "rank_flip": ranking.rank_flip,
                           "eligibility_instability": ranking.eligibility_instability}
            details = {"status": ranking.status.value, "candidates": len(ranking.scores)}
            session.add(AuditEvent(case_id=case_id, run_id=run_id, slick_id=slick_id,
                                   event_type="ranking_completed", details=details))
            if published_decision is not None:
                decision = published_decision.decision
                run.decision_state = decision.state.value
                run.reason_codes = [code.value for code in decision.reason_codes]
                run.decided_at = datetime.now(UTC)
                run.quality = {**run.quality, "degraded": decision.degraded}
                session.add(AuditEvent(
                    case_id=case_id, run_id=run_id, slick_id=slick_id,
                    event_type="decision_published",
                    details=decision.model_dump(mode="json")))
    except BaseException:
        if published:
            store.discard(key)
        raise
    return ranking.status
