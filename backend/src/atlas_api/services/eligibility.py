"""Run admission gate for slicks (C08, D30). The execution workflow must call it before any job.

A refusal is not an attribution outcome: no run or decision is created. Acceptance means accepted
for investigation, not confirmation that the slick is oil.
"""

import uuid
from enum import StrEnum

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound
from atlas_api.models import AuditEvent, ReviewStatus, Slick
from atlas_api.repositories.slicks import SlickRepository


class RefusalReason(StrEnum):
    SLICK_NOT_REVIEWED = "SLICK_NOT_REVIEWED"
    SLICK_REJECTED = "SLICK_REJECTED"


REFUSALS = {
    ReviewStatus.PENDING: RefusalReason.SLICK_NOT_REVIEWED,
    ReviewStatus.REJECTED: RefusalReason.SLICK_REJECTED,
}


class RunRefused(Exception):
    def __init__(self, reason: RefusalReason, slick_id: uuid.UUID) -> None:
        super().__init__(reason.value)
        self.reason, self.slick_id = reason, slick_id


def require_eligible_slick(engine: Engine, case_id: uuid.UUID, slick_id: uuid.UUID) -> Slick:
    """Return the accepted slick version, or record the attempt and raise RunRefused.

    Uses its own transaction, so the audit event survives whatever the caller does next. A caller
    that creates a job must re-check under a row lock in its job transaction.
    """
    with Session(engine, expire_on_commit=False) as session, session.begin():
        row = SlickRepository(session).get(case_id, slick_id)
        if row is None:
            raise NotFound("slick")
        slick = row[0]
        reason = REFUSALS.get(ReviewStatus(slick.review_status))
        if reason is not None:
            session.add(
                AuditEvent(
                    case_id=case_id,
                    slick_id=slick_id,
                    event_type="run_refused",
                    details={"reason": reason.value, "version": slick.version},
                )
            )
    if reason is not None:
        raise RunRefused(reason, slick_id)
    return slick
