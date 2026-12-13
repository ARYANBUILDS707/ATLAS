import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas_api.models import Case


class CaseRepository:
    """Queries only; the caller owns the transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, case: Case) -> Case:
        self.session.add(case)
        self.session.flush()
        self.session.refresh(case)
        return case

    def get(self, case_id: uuid.UUID) -> Case | None:
        return self.session.get(Case, case_id)

    def page(self, limit: int, offset: int) -> tuple[list[Case], int]:
        # id breaks ties between rows created in the same instant.
        query = select(Case).order_by(Case.created_at.desc(), Case.id.desc())
        items = list(self.session.scalars(query.limit(limit).offset(offset)))
        total = self.session.scalar(select(func.count()).select_from(Case))
        return items, total
