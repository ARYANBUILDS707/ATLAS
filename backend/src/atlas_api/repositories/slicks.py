import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas_api.models import Asset, Case, Slick


class SlickRepository:
    """Queries only; the caller owns the transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def lock_case(self, case_id: uuid.UUID) -> Case | None:
        """Serializes version assignment for one case."""
        return self.session.scalar(select(Case).where(Case.id == case_id).with_for_update())

    def next_version(self, case_id: uuid.UUID) -> int:
        current = self.session.scalar(
            select(func.max(Slick.version)).where(Slick.case_id == case_id)
        )
        return (current or 0) + 1

    def has_asset(self, case_id: uuid.UUID, kind: str, sha256: str) -> bool:
        query = select(Asset.id).where(
            Asset.case_id == case_id, Asset.kind == kind, Asset.sha256 == sha256
        )
        return self.session.scalar(query) is not None

    def get(self, case_id: uuid.UUID, slick_id: uuid.UUID, lock: bool = False):
        """(slick, asset), only if the slick belongs to this case."""
        query = self._joined().where(Slick.case_id == case_id, Slick.id == slick_id)
        if lock:
            query = query.with_for_update(of=Slick)
        return self.session.execute(query).one_or_none()

    def page(self, case_id: uuid.UUID, limit: int, offset: int):
        query = self._joined().where(Slick.case_id == case_id).order_by(Slick.version)
        total = self.session.scalar(
            select(func.count()).select_from(Slick).where(Slick.case_id == case_id)
        )
        return self.session.execute(query.limit(limit).offset(offset)).all(), total

    @staticmethod
    def _joined():
        return select(Slick, Asset).join(Asset, Asset.id == Slick.asset_id)
