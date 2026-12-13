"""The complete investigation for one accepted slick and one forcing file, for M3.4 to run as a job.

backtrack -> AIS correlation -> preliminary ranking -> forward consistency -> decision. Each stage
records its own artifacts and audit events. Nothing here may run inside an HTTP request.
"""

import uuid
from dataclasses import dataclass

from atlas_science.config import ScientificConfig
from atlas_science.decisions import Decision, DecisionState, ReasonCode
from atlas_science.preflight import PreflightFailed
from atlas_science.ranking import PreliminaryStatus
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from atlas_api.models import Run
from atlas_api.services.backtrack import backtrack_stored_case
from atlas_api.services.correlate import correlate_stored_run
from atlas_api.services.forward import forward_stored_run
from atlas_api.services.rank import rank_stored_run
from atlas_api.storage import LocalArtifactStore


@dataclass(frozen=True)
class InferenceResult:
    run_id: uuid.UUID | None  # None when forcing could not support a run
    decision: Decision
    preflight_failures: tuple[str, ...] = ()


def run_inference(
    engine: Engine,
    store: LocalArtifactStore,
    case_id: uuid.UUID,
    slick_id: uuid.UUID,
    forcing_asset_id: uuid.UUID,
    config: ScientificConfig,
    seed: int,
) -> InferenceResult:
    """Raises RunRefused for a slick that is not accepted: that is not a scientific decision."""
    try:
        run_id = backtrack_stored_case(
            engine, store, case_id, slick_id, forcing_asset_id, config, seed)
    except PreflightFailed as error:
        decision = Decision(state=DecisionState.BLOCKED,
                            reason_codes=(ReasonCode.INVALID_FORCING,), degraded=False)
        return InferenceResult(
            None, decision, tuple(finding.code.value for finding in error.report.failures))

    correlate_stored_run(engine, store, case_id, run_id)
    status = rank_stored_run(engine, store, case_id, run_id)
    if status == PreliminaryStatus.AWAITING_FORWARD_TEST:
        forward_stored_run(engine, store, case_id, run_id)
    with Session(engine) as session:
        run = session.get(Run, run_id)
        decision = Decision(
            state=run.decision_state,
            reason_codes=tuple(run.reason_codes),
            degraded=bool(run.quality.get("degraded")),
        )
    return InferenceResult(run_id, decision)
