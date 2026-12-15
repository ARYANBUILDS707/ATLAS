"""Gated entry point for backtracking a stored slick with stored forcing.

It runs in the calling process. There is no job, endpoint or executor yet; whatever adds them must
call this function and must not run it inside an HTTP request.

A run record is written only for a completed backtrack whose artifacts are all published. Its
decision stays empty: no attribution has been made.
"""

import hashlib
import uuid
from collections.abc import Callable

from atlas_science.artifacts import build_artifacts, dependency_versions
from atlas_science.backtrack import backtrack
from atlas_science.config import ScientificConfig, canonical_json
from atlas_science.density import Quality
from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.preflight import PreflightFailed
from geoalchemy2.shape import to_shape
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import Asset, AssetKind, AuditEvent, Case, ReviewStatus, Run
from atlas_api.repositories.slicks import SlickRepository
from atlas_api.services.eligibility import require_eligible_slick
from atlas_api.storage import LocalArtifactStore, run_artifact_key


def _invalid(message: str, field: str) -> Rejected:
    return Rejected(422, "validation_error", message, field)


def _load(engine: Engine, case_id, slick_id, forcing_asset_id, config):
    with Session(engine) as session, session.begin():
        case = session.get(Case, case_id)
        row = SlickRepository(session).get(case_id, slick_id)
        if case is None or row is None:
            raise NotFound("slick")
        forcing = session.scalar(select(Asset).where(
            Asset.case_id == case_id, Asset.id == forcing_asset_id,
            Asset.kind == AssetKind.FORCING,
        ))
        if forcing is None:
            raise NotFound("forcing asset")
        if config.transport.horizon_hours > case.horizon_hours:
            raise _invalid("exceeds the case horizon", "config.transport.horizon_hours")
        slick, slick_asset = row
        snapshot = {
            "case_id": str(case_id),
            "slick_id": str(slick_id),
            "slick_version": slick.version,
            "slick_sha256": slick_asset.sha256,
            "forcing_asset_id": str(forcing_asset_id),
            "forcing_sha256": forcing.sha256,
            "observation_time": slick.observed_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        return to_shape(slick.geometry), slick.observed_at, forcing.storage_key, snapshot


def backtrack_stored_case(
    engine: Engine,
    store: LocalArtifactStore,
    case_id: uuid.UUID,
    slick_id: uuid.UUID,
    forcing_asset_id: uuid.UUID,
    config: ScientificConfig,
    seed: int,
    *,
    run_id: uuid.UUID | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> uuid.UUID:
    """Return the run ID. Raises RunRefused, PreflightFailed, NotFound or Rejected.

    With `run_id` the results fill a run already admitted with these inputs; its snapshot is
    immutable and is the provenance recorded in the artifacts.
    """
    if not 0 <= seed < 2**63:
        raise _invalid("must be a non-negative 63-bit integer", "seed")
    require_eligible_slick(engine, case_id, slick_id)  # records the attempt if refused
    geometry, observed_at, forcing_key, snapshot = _load(
        engine, case_id, slick_id, forcing_asset_id, config
    )
    content = store.read(forcing_key)
    if hashlib.sha256(content).hexdigest() != snapshot["forcing_sha256"]:
        raise Rejected(409, "conflict", "the stored forcing file does not match its checksum")

    try:  # computation happens outside any database transaction
        result = backtrack(
            NetcdfForcingProvider(content).field, geometry, observed_at, config, seed,
            should_cancel=should_cancel,
        )
    except PreflightFailed as error:
        with Session(engine) as session, session.begin():
            session.add(AuditEvent(
                case_id=case_id, slick_id=slick_id, event_type="backtrack_refused",
                details={"failures": [finding.code.value for finding in error.report.failures],
                         "forcing_sha256": snapshot["forcing_sha256"],
                         "config_hash": config.sha256()},
            ))
        raise

    admitted = run_id is not None
    if admitted:
        with Session(engine) as session:
            snapshot = session.get(Run, run_id).input_snapshot
    else:
        run_id = uuid.uuid4()
    files = build_artifacts(result, snapshot)
    published: list[str] = []
    refused = False
    try:
        with Session(engine) as session, session.begin():
            slick, _ = SlickRepository(session).get(case_id, slick_id, lock=True)
            if slick.review_status != ReviewStatus.ACCEPTED:  # rejected while computing
                refused = True
            else:
                artifacts = {}
                for name, data in files.items():
                    key = run_artifact_key(case_id, run_id, name)
                    store.publish(key, data)
                    published.append(key)
                    artifacts[name] = {
                        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                    }
                quality = result.density.quality
                computed = dict(
                    dependency_versions=dependency_versions(),
                    quality={q.name.lower(): int((quality == q).sum()) for q in Quality},
                    summary={"kind": "backtrack", "artifacts": artifacts},
                )
                if admitted:
                    run = session.get(Run, run_id, with_for_update=True)
                    if run.summary:
                        raise Rejected(409, "conflict", "this run already has results")
                    run.quality, run.summary = computed["quality"], computed["summary"]
                else:
                    session.add(Run(
                        id=run_id,
                        case_id=case_id,
                        slick_id=slick_id,
                        config=config.model_dump(mode="json"),
                        config_schema_version=config.schema_version,
                        config_hash=config.sha256(),
                        input_snapshot=snapshot,
                        input_hash=hashlib.sha256(
                            canonical_json(snapshot).encode()).hexdigest(),
                        seed=seed,
                        **computed,
                    ))
                session.flush()
                session.add(AuditEvent(
                    case_id=case_id, run_id=run_id, slick_id=slick_id,
                    event_type="backtrack_completed", details={"seed": seed},
                ))
    except BaseException:
        for key in published:
            store.discard(key)
        raise
    if refused:
        require_eligible_slick(engine, case_id, slick_id)  # audits and raises
    return run_id
