"""Admit a scientific run: check every input, freeze a snapshot, queue a job.

A refusal is not an attribution outcome. No run is created and no decision is produced; the reason
is returned and recorded in the audit trail.
"""

import hashlib
import uuid

from atlas_science.config import canonical_json
from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.methodology import approved_config
from atlas_science.preflight import preflight
from atlas_science.validation import METHODOLOGY_ID
from geoalchemy2.shape import to_shape
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.jobs import JobState
from atlas_api.models import Asset, AssetKind, AuditEvent, Case, Job, ReviewStatus, Run
from atlas_api.provenance import code_commit, runtime_versions
from atlas_api.repositories.slicks import SlickRepository
from atlas_api.repositories.tracks import accepted_digest
from atlas_api.schemas.runs import RunCreate, RunAccepted
from atlas_api.services.eligibility import RunRefused, require_eligible_slick
from atlas_api.storage import LocalArtifactStore

ACTIVE = (JobState.QUEUED, JobState.RUNNING)


def _audit(engine: Engine, case_id, slick_id, details: dict) -> None:
    with Session(engine) as session, session.begin():
        session.add(AuditEvent(case_id=case_id, slick_id=slick_id, event_type="run_refused",
                               details=details))


def admit_run(
    engine: Engine,
    store: LocalArtifactStore,
    case_id: uuid.UUID,
    request: RunCreate,
    *,
    timeout_seconds: int,
    max_active_jobs: int,
) -> RunAccepted:
    """Raises RunRefused, Rejected or NotFound. Computes only the bounded preflight."""
    slick_id = request.slick_id
    require_eligible_slick(engine, case_id, slick_id)  # records the attempt if refused

    with Session(engine) as session, session.begin():
        case = session.get(Case, case_id)
        forcing = session.scalar(select(Asset).where(
            Asset.case_id == case_id, Asset.id == request.forcing_asset_id,
            Asset.kind == AssetKind.FORCING,
        ))
        if forcing is None:
            raise NotFound("forcing asset")
        slick = SlickRepository(session).get(case_id, slick_id)[0]
        geometry, observed_at = to_shape(slick.geometry), slick.observed_at
        forcing_key, forcing_sha = forcing.storage_key, forcing.sha256
        horizon = request.horizon_hours or case.horizon_hours
        if horizon > case.horizon_hours:
            raise Rejected(422, "validation_error", "exceeds the case horizon", "horizon_hours")
        has_ais = session.scalar(select(func.count()).select_from(Asset).where(
            Asset.case_id == case_id, Asset.kind == AssetKind.AIS))

    if not has_ais:
        _audit(engine, case_id, slick_id, {"reason": "AIS_DATASET_MISSING"})
        raise Rejected(409, "run_refused", "no AIS dataset is attached to the case",
                       details=[("ais", "AIS_DATASET_MISSING")])

    config = approved_config(horizon)
    content = store.read(forcing_key)
    if hashlib.sha256(content).hexdigest() != forcing_sha:
        raise Rejected(409, "conflict", "the stored forcing file does not match its checksum")
    report = preflight(NetcdfForcingProvider(content).field, geometry, observed_at, config)
    if not report.passed:
        failures = [(finding.code.value, finding.message) for finding in report.failures]
        _audit(engine, case_id, slick_id, {
            "reason": "PREFLIGHT_FAILED", "failures": [code for code, _ in failures],
            "forcing_sha256": forcing_sha, "config_hash": config.sha256(),
        })
        raise Rejected(422, "preflight_failed",
                       "the environmental data cannot support this investigation",
                       details=failures)

    run_id, job_id = uuid.uuid4(), uuid.uuid4()
    with Session(engine) as session, session.begin():
        slicks = SlickRepository(session)
        slicks.lock_case(case_id)  # serializes with AIS intake and other admissions
        slick, slick_asset = slicks.get(case_id, slick_id, lock=True)
        refused = slick.review_status != ReviewStatus.ACCEPTED
        if not refused:
            active = session.scalar(
                select(func.count()).select_from(Job).where(Job.state.in_(ACTIVE)))
            if active >= max_active_jobs:
                raise Rejected(429, "queue_full", "too many jobs are queued or running")
            ais = session.execute(select(Asset.id, Asset.sha256, Asset.data_mode).where(
                Asset.case_id == case_id, Asset.kind == AssetKind.AIS).order_by(Asset.id)).all()
            snapshot = {
                "case_id": str(case_id),
                "slick_id": str(slick_id),
                "slick_version": slick.version,
                "slick_sha256": slick_asset.sha256,
                "forcing_asset_id": str(request.forcing_asset_id),
                "forcing_sha256": forcing_sha,
                "observation_time": slick.observed_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "ais_assets": [{"id": str(i), "sha256": digest} for i, digest, _ in ais],
                "ais_points_sha256": accepted_digest(session, case_id),
                "data_modes": sorted({slick_asset.data_mode, *(mode for *_, mode in ais),
                                      session.get(Asset, request.forcing_asset_id).data_mode}),
                "methodology_id": METHODOLOGY_ID,
            }
            session.add(Run(
                id=run_id,
                case_id=case_id,
                slick_id=slick_id,
                config=config.model_dump(mode="json"),
                config_schema_version=config.schema_version,
                config_hash=config.sha256(),
                input_snapshot=snapshot,
                input_hash=hashlib.sha256(canonical_json(snapshot).encode()).hexdigest(),
                seed=request.seed,
                code_commit=code_commit(),
                dependency_versions=runtime_versions(),
            ))
            session.flush()
            session.add(Job(id=job_id, run_id=run_id, timeout_seconds=timeout_seconds))
            session.add(AuditEvent(case_id=case_id, run_id=run_id, slick_id=slick_id,
                                   event_type="run_admitted", details={"job_id": str(job_id)}))
    if refused:  # rejected between the check and the lock
        require_eligible_slick(engine, case_id, slick_id)
        raise RunRefused(None, slick_id)
    return RunAccepted(run_id=run_id, job_id=job_id)
