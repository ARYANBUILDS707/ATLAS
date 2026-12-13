import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from atlas_api.db import get_session
from atlas_api.schemas.common import ApiError
from atlas_api.schemas.forcing import PreflightRequest, PreflightResponse
from atlas_api.services.preflight import PreflightService

router = APIRouter(prefix="/cases/{case_id}", tags=["preflight"])


@router.post(
    "/preflight",
    response_model=PreflightResponse,
    responses={code: {"model": ApiError} for code in (404, 409, 422, 503)},
)
def run_preflight(
    case_id: uuid.UUID,
    data: PreflightRequest,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> PreflightResponse:
    """A report is returned with 200 whether or not the inputs pass; read `report.passed`."""
    return PreflightService(session, request.app.state.artifacts).run(case_id, data)
