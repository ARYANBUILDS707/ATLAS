import uuid

from geoalchemy2 import WKTElement
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound
from atlas_api.models import AuditEvent, Case
from atlas_api.repositories.cases import CaseRepository
from atlas_api.schemas.cases import CaseCreate, CaseList, CaseRename, CaseResponse


def _envelope(data: CaseCreate) -> WKTElement | None:
    box = data.bounding_box
    if box is None:
        return None
    corners = [
        (box.min_lon, box.min_lat),
        (box.max_lon, box.min_lat),
        (box.max_lon, box.max_lat),
        (box.min_lon, box.max_lat),
        (box.min_lon, box.min_lat),
    ]
    ring = ", ".join(f"{lon!r} {lat!r}" for lon, lat in corners)
    return WKTElement(f"POLYGON(({ring}))", srid=4326)


class CaseService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.cases = CaseRepository(session)

    def create(self, data: CaseCreate) -> CaseResponse:
        """The case and its audit event are committed together or not at all."""
        with self.session.begin():
            case = self.cases.add(
                Case(
                    title=data.title,
                    data_mode=data.data_mode,
                    observation_time=data.observation_time,
                    horizon_hours=data.horizon_hours,
                    bounding_box=_envelope(data),
                )
            )
            self.session.add(AuditEvent(case_id=case.id, event_type="case_created"))
            response = CaseResponse.from_model(case)
        return response

    def rename(self, case_id: uuid.UUID, data: CaseRename) -> CaseResponse:
        """Change the title only, with an audit event holding the old and new titles."""
        with self.session.begin():
            case = self.cases.get(case_id)
            if case is None:
                raise NotFound("case")
            old = case.title
            case.title = data.title
            self.session.add(AuditEvent(case_id=case.id, event_type="case_renamed",
                                        details={"old_title": old, "new_title": data.title}))
            response = CaseResponse.from_model(case)
        return response

    def get(self, case_id: uuid.UUID) -> CaseResponse:
        case = self.cases.get(case_id)
        if case is None:
            raise NotFound("case")
        return CaseResponse.from_model(case)

    def page(self, limit: int, offset: int) -> CaseList:
        items, total = self.cases.page(limit, offset)
        return CaseList(
            items=[CaseResponse.from_model(case) for case in items],
            total=total,
            limit=limit,
            offset=offset,
        )
