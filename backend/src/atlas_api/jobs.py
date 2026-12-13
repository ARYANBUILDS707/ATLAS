"""Job lifecycle rules (amendment A06) and the executor interface. No executor is implemented."""

import uuid
from enum import StrEnum
from typing import Protocol


class JobState(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


# QUEUED -> FAILED covers execution interrupted before it started, e.g. an API restart.
ALLOWED_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.QUEUED: frozenset({JobState.RUNNING, JobState.CANCELLED, JobState.FAILED}),
    JobState.RUNNING: frozenset({JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}),
    JobState.SUCCEEDED: frozenset(),
    JobState.FAILED: frozenset(),
    JobState.CANCELLED: frozenset(),
}


class InvalidTransition(ValueError):
    pass


def check_transition(current: JobState, new: JobState, error_code: str | None = None) -> None:
    """Raise unless the move is allowed. A failure must carry a structured reason."""
    if new not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransition(f"job cannot move from {current} to {new}")
    if new is JobState.FAILED and not error_code:
        raise InvalidTransition("a failed job requires an error_code")


class JobExecutor(Protocol):
    def submit(self, job_id: uuid.UUID) -> None:
        """Start a persisted QUEUED job outside the HTTP request."""
        ...

    def cancel(self, job_id: uuid.UUID) -> None:
        """Request cooperative cancellation."""
        ...
