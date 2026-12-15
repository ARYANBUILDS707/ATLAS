"""Run one queued investigation in a worker process.

Stages are the existing services; each computes outside any transaction and records its artifacts.
Nothing they record is served until the job itself is SUCCEEDED.
"""

import logging
import time
import uuid

from atlas_science.config import ScientificConfig
from atlas_science.preflight import PreflightFailed
from atlas_science.ranking import PreliminaryStatus
from atlas_science.transport import Cancelled
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from atlas_api.config import Settings
from atlas_api.db import make_engine
from atlas_api.errors import Rejected
from atlas_api.jobs import JobState
from atlas_api.models import Candidate, Job, Run
from atlas_api.reporting.package import publish_evidence
from atlas_api.services import job_state
from atlas_api.services.backtrack import backtrack_stored_case
from atlas_api.services.correlate import correlate_stored_run
from atlas_api.services.eligibility import RunRefused
from atlas_api.services.forecasting import forecast_stored_run
from atlas_api.services.forward import forward_stored_run
from atlas_api.services.rank import rank_stored_run
from atlas_api.storage import LocalArtifactStore

logger = logging.getLogger("atlas_api.worker")

_POLL_S = 0.25


class Monitor:
    """Cooperative stop signal: a recorded cancellation or an expired time limit."""

    def __init__(self, engine: Engine, job_id: uuid.UUID, timeout_seconds: float) -> None:
        self.engine, self.job_id = engine, job_id
        self.deadline = time.monotonic() + timeout_seconds
        self.timed_out = False
        self._stop = False
        self._checked = 0.0

    def __call__(self) -> bool:
        now = time.monotonic()
        if now >= self.deadline:
            self.timed_out = self._stop = True
        elif not self._stop and now - self._checked >= _POLL_S:
            self._checked = now
            self._stop = job_state.cancel_requested(self.engine, self.job_id)
        return self._stop

    def stage(self, name: str, **counters: int) -> None:
        job_state.report(self.engine, self.job_id, name, counters)
        self._checked = 0.0  # read the flag again at every stage boundary
        if self():
            raise Cancelled


def _run_inputs(engine: Engine, job_id: uuid.UUID, run_id: uuid.UUID):
    with Session(engine) as session:
        run = session.get(Run, run_id)
        return (run.case_id, run.slick_id, uuid.UUID(run.input_snapshot["forcing_asset_id"]),
                ScientificConfig.model_validate(run.config), run.seed,
                session.get(Job, job_id).timeout_seconds)


def _investigate(engine, store, monitor, case_id, run_id, slick_id, forcing_id, config, seed):
    transport = config.transport
    monitor.stage("backtracking",
                  particles=transport.members * transport.particles_per_member,
                  members=transport.members)
    backtrack_stored_case(engine, store, case_id, slick_id, forcing_id, config, seed,
                          run_id=run_id, should_cancel=monitor)
    with Session(engine) as session:
        slices = sum(session.get(Run, run_id).quality.values())
    monitor.stage("ais_correlation", time_slices=slices)
    vessels = correlate_stored_run(engine, store, case_id, run_id)
    monitor.stage("ranking", vessels=vessels)
    status = rank_stored_run(engine, store, case_id, run_id)
    if status == PreliminaryStatus.AWAITING_FORWARD_TEST:
        with Session(engine) as session:
            tested = len(session.get(Run, run_id).summary["ranking"]["shortlist"])
        monitor.stage("forward_testing", shortlisted=tested)
        forward_stored_run(engine, store, case_id, run_id, should_cancel=monitor)
    monitor.stage("forecasting")
    forecast_stored_run(engine, store, case_id, run_id, should_cancel=monitor)
    with Session(engine) as session:
        candidates = session.scalar(
            select(func.count()).select_from(Candidate).where(Candidate.run_id == run_id))
    monitor.stage("reporting", candidates=candidates)
    publish_evidence(engine, store, run_id)
    monitor.stage("publishing")


def execute_job(settings: Settings, job_id: uuid.UUID) -> None:
    """Claim and run one job. Safe to call again: only a QUEUED job is ever executed."""
    engine = make_engine(settings)
    try:
        run_id = job_state.claim(engine, job_id)
        if run_id is None:
            return
        _execute(engine, settings, job_id, run_id)
    finally:
        engine.dispose()


def _execute(engine, settings, job_id, run_id) -> None:
    def fail(code: str, message: str) -> None:
        job_state.end(engine, job_id, JobState.FAILED, code, message)

    try:
        case_id, slick_id, forcing_id, config, seed, limit = _run_inputs(engine, job_id, run_id)
        monitor = Monitor(engine, job_id, min(limit, settings.job_timeout_seconds))
        store = LocalArtifactStore(settings.artifact_root)
        _investigate(engine, store, monitor, case_id, run_id, slick_id, forcing_id, config, seed)
        job_state.finish(engine, job_id)
    except Cancelled:
        if monitor.timed_out:
            fail("TIMEOUT", "the job exceeded its time limit")
        else:
            job_state.end(engine, job_id, JobState.CANCELLED)
    except RunRefused as error:
        fail(error.reason.value, "the observation is no longer accepted for investigation")
    except PreflightFailed as error:
        fail("PREFLIGHT_FAILED", ", ".join(f.code.value for f in error.report.failures))
    except Rejected as error:  # server-authored messages only
        code = "INPUT_CHANGED" if "changed after" in error.message else "INPUT_INTEGRITY"
        fail(code, error.message)
    except Exception as error:  # the log keeps the trace; the job keeps no internal detail
        logger.exception("job %s failed", job_id)
        fail("INTERNAL_ERROR", f"the worker raised {type(error).__name__}")
