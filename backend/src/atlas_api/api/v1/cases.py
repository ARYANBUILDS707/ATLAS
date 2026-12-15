import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from atlas_api.db import get_session
from atlas_api.schemas.cases import CaseCreate, CaseList, CaseRename, CaseResponse
from atlas_api.schemas.common import ApiError
from atlas_api.services.cases import CaseService

router = APIRouter(
    prefix="/cases",
    tags=["cases"],
    responses={422: {"model": ApiError}, 503: {"model": ApiError}},
)


def service(session: Annotated[Session, Depends(get_session)]) -> CaseService:
    return CaseService(session)


Service = Annotated[CaseService, Depends(service)]


@router.post("", status_code=201, response_model=CaseResponse)
def create_case(data: CaseCreate, cases: Service, response: Response) -> CaseResponse:
    case = cases.create(data)
    response.headers["Location"] = f"/api/v1/cases/{case.id}"
    return case


@router.get("", response_model=CaseList)
def list_cases(
    cases: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> CaseList:
    return cases.page(limit, offset)


@router.get("/{case_id}", response_model=CaseResponse, responses={404: {"model": ApiError}})
def get_case(case_id: uuid.UUID, cases: Service) -> CaseResponse:
    return cases.get(case_id)


@router.patch("/{case_id}", response_model=CaseResponse, responses={404: {"model": ApiError}})
def rename_case(case_id: uuid.UUID, data: CaseRename, cases: Service) -> CaseResponse:
    """Correct a case title; recorded in the audit log. No scientific field can change."""
    return cases.rename(case_id, data)
