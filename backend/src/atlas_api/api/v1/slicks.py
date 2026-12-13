import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from atlas_api.db import get_session
from atlas_api.schemas.common import ApiError
from atlas_api.schemas.slicks import ReviewRequest, SlickDetail, SlickList
from atlas_api.services.slicks import SlickService

router = APIRouter(
    prefix="/cases/{case_id}",
    tags=["slicks"],
    responses={404: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError}},
)


def service(request: Request, session: Annotated[Session, Depends(get_session)]) -> SlickService:
    return SlickService(session, request.app.state.artifacts)


Service = Annotated[SlickService, Depends(service)]


@router.post("/review", response_model=SlickDetail, responses={409: {"model": ApiError}})
def review_slick(case_id: uuid.UUID, data: ReviewRequest, slicks: Service) -> SlickDetail:
    return slicks.review(case_id, data)


@router.get("/slicks", response_model=SlickList)
def list_slicks(
    case_id: uuid.UUID,
    slicks: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> SlickList:
    return slicks.page(case_id, limit, offset)


@router.get("/slicks/{slick_id}", response_model=SlickDetail)
def get_slick(case_id: uuid.UUID, slick_id: uuid.UUID, slicks: Service) -> SlickDetail:
    return slicks.get(case_id, slick_id)
