"""Job state changes. Every change is one short transaction on a locked row."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.jobs import InvalidTransition, JobState, check_transition
from atlas_api.models import Job


def _locked(session: Session, job_id: uuid.UUID) -> Job:
    job = session.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise NotFound("job")
    return job


def _move(job: Job, state: JobState, error_code: str | None = None,
          message: str | None = None) -> None:
    check_transition(JobState(job.state), state, error_code)
    job.state = state
    job.error_code, job.error_message = error_code, message
    now = datetime.now(UTC)
    if state is JobState.RUNNING:
        job.started_at = now
    else:
        job.finished_at = now


def claim(engine: Engine, job_id: uuid.UUID) -> uuid.UUID | None:
    """QUEUED -> RUNNING for exactly one caller. Returns the run ID, or None."""
    with Session(engine) as session, session.begin():
        job = _locked(session, job_id)
        if job.state != JobState.QUEUED or job.cancel_requested:
            return None
        _move(job, JobState.RUNNING)
        return job.run_id


def finish(engine: Engine, job_id: uuid.UUID) -> JobState:
    """The single publication point: results are served only once a job is SUCCEEDED.

    A cancellation recorded before this lock wins; one that arrives after it is refused.
    """
    with Session(engine) as session, session.begin():
        job = _locked(session, job_id)
        state = JobState.CANCELLED if job.cancel_requested else JobState.SUCCEEDED
        _move(job, state)
        job.stage = "complete" if state is JobState.SUCCEEDED else job.stage
        return state


def end(engine: Engine, job_id: uuid.UUID, state: JobState, error_code: str | None = None,
        message: str | None = None, only: tuple[JobState, ...] = (JobState.RUNNING,)) -> bool:
    """Move an unfinished job to a final state. False if it was not in one of `only`."""
    with Session(engine) as session, session.begin():
        job = _locked(session, job_id)
        if JobState(job.state) not in only:
            return False
        _move(job, state, error_code, message)
        return True


def request_cancel(engine: Engine, job_id: uuid.UUID) -> None:
    """A queued job ends now; a running one is asked to stop."""
    with Session(engine) as session, session.begin():
        job = _locked(session, job_id)
        job.cancel_requested = True
        try:
            if job.state == JobState.QUEUED:
                _move(job, JobState.CANCELLED)
            elif job.state != JobState.RUNNING:
                raise InvalidTransition(f"job cannot move from {job.state} to CANCELLED")
        except InvalidTransition:
            raise Rejected(409, "conflict", f"the job is already {job.state}") from None


def report(engine: Engine, job_id: uuid.UUID, stage: str | None = None,
           counters: dict[str, int] | None = None) -> None:
    with Session(engine) as session, session.begin():
        job = _locked(session, job_id)
        if job.state == JobState.RUNNING:
            job.stage = stage or job.stage
            job.counters = {**(job.counters or {}), **(counters or {})}


def cancel_requested(engine: Engine, job_id: uuid.UUID) -> bool:
    with Session(engine) as session:
        return bool(session.scalar(select(Job.cancel_requested).where(Job.id == job_id)))
