"""Bounded local process pool (A06, D06). Job state lives in the database, not in the pool.

Assumes a single API instance: at startup, anything left unfinished belonged to a previous process.
"""

import logging
import multiprocessing
import signal
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from functools import partial

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from atlas_api.config import Settings
from atlas_api.jobs import JobState
from atlas_api.models import Job
from atlas_api.services import job_state, worker

logger = logging.getLogger("atlas_api.executor")

MAX_ATTEMPTS = 3
UNFINISHED = (JobState.QUEUED, JobState.RUNNING)


def _ignore_interrupt() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the API process coordinates shutdown


class ProcessPoolJobExecutor:
    def __init__(self, settings: Settings, engine: Engine) -> None:
        self.settings, self.engine = settings, engine
        self._pool: ProcessPoolExecutor | None = None
        self._lock = threading.Lock()
        self._closing = False
        self._detections: dict[str, Future] = {}  # SAR detections; results live in the store

    def _ensure_pool(self) -> ProcessPoolExecutor:
        if self._pool is None:  # created on first use; spawn works the same on macOS and Linux
            self._pool = ProcessPoolExecutor(
                max_workers=self.settings.job_workers,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=_ignore_interrupt,
            )
        return self._pool

    def processes(self) -> list:
        with self._lock:
            return list((self._pool._processes or {}).values()) if self._pool else []

    def submit(self, job_id: uuid.UUID) -> None:
        with self._lock:
            pool = self._ensure_pool()
            future = pool.submit(worker.execute_job, self.settings, job_id)
        future.add_done_callback(partial(self._done, job_id, pool))

    def submit_detection(self, key: str, task: Callable, *args: object) -> bool:
        """False if the queue is full. A finished entry is replaced, so a failure can be retried."""
        with self._lock:
            current = self._detections.get(key)
            if current is not None and not current.done():
                return True
            if sum(not f.done() for f in self._detections.values()) >= self.settings.max_active_jobs:
                return False
            pool = self._ensure_pool()
            future = self._detections[key] = pool.submit(task, *args)
        future.add_done_callback(partial(self._detected, pool))
        return True

    def detection(self, key: str) -> Future | None:
        with self._lock:
            return self._detections.get(key)

    def _detected(self, pool: ProcessPoolExecutor, future: Future) -> None:
        if not future.cancelled() and isinstance(future.exception(), BrokenProcessPool):
            with self._lock:
                if self._pool is pool:
                    self._pool = None

    def cancel(self, job_id: uuid.UUID) -> None:
        job_state.request_cancel(self.engine, job_id)

    def _done(self, job_id: uuid.UUID, pool: ProcessPoolExecutor, future: Future) -> None:
        """Record what a worker could not record itself."""
        try:
            if future.cancelled():
                job_state.end(self.engine, job_id, JobState.FAILED, "INTERRUPTED",
                              "the API stopped before the job started", only=UNFINISHED)
                return
            error = future.exception()
            if error is None:
                return
            logger.error("job %s: worker error %s", job_id, type(error).__name__)
            if not isinstance(error, BrokenProcessPool):
                job_state.end(self.engine, job_id, JobState.FAILED, "WORKER_ERROR",
                              f"the worker raised {type(error).__name__}", only=UNFINISHED)
                return
            with self._lock:
                if self._pool is pool:  # a broken pool cannot take more work
                    self._pool = None
            if job_state.end(self.engine, job_id, JobState.FAILED, "WORKER_CRASHED",
                             "the worker process ended unexpectedly"):
                return
            self._resubmit(job_id)
        except Exception:  # a callback must never take the management thread down
            logger.exception("could not record the outcome of job %s", job_id)

    def _resubmit(self, job_id: uuid.UUID) -> None:
        """A job that was still queued when another worker crashed."""
        with Session(self.engine) as session, session.begin():
            job = session.get(Job, job_id, with_for_update=True)
            if job is None or job.state != JobState.QUEUED:
                return
            job.attempt += 1
            attempt = job.attempt
        if attempt > MAX_ATTEMPTS or self._closing:
            job_state.end(self.engine, job_id, JobState.FAILED, "WORKER_CRASHED",
                          "the worker pool kept failing", only=UNFINISHED)
        else:
            self.submit(job_id)

    def recover(self) -> int:
        """Fail every job a previous process left unfinished (A06, D28)."""
        with Session(self.engine) as session:
            stale = session.scalars(select(Job.id).where(Job.state.in_(UNFINISHED))).all()
        for job_id in stale:
            job_state.end(self.engine, job_id, JobState.FAILED, "INTERRUPTED",
                          "the API restarted before the job finished", only=UNFINISHED)
        return len(stale)

    def shutdown(self) -> None:
        """Let running jobs finish; queued ones are recorded as interrupted."""
        self._closing = True
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
