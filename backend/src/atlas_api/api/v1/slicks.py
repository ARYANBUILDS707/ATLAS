import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from atlas_api.db import get_session
from atlas_api.errors import Rejected
from atlas_api.models import DataMode
from atlas_api.schemas.common import ApiError, Sha256, Text_
from atlas_api.schemas.slicks import ReviewRequest, SlickDetail, SlickList
from atlas_api.services.slicks import Provenance, SlickService

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
# Requiring a JSON media type means a browser cannot send this cross-origin without a preflight.
UPLOAD_TYPES = ("application/geo+json", "application/json")

router = APIRouter(
    prefix="/cases/{case_id}",
    tags=["slicks"],
    responses={404: {"model": ApiError}, 422: {"model": ApiError}, 503: {"model": ApiError}},
)


def service(request: Request, session: Annotated[Session, Depends(get_session)]) -> SlickService:
    return SlickService(session, request.app.state.artifacts)


Service = Annotated[SlickService, Depends(service)]


async def upload_body(request: Request) -> bytes:
    """The raw request body, read no further than the size limit."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() not in UPLOAD_TYPES:
        raise Rejected(415, "unsupported_media_type", "send application/geo+json")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD_BYTES:
            raise Rejected(413, "payload_too_large", f"limit is {MAX_UPLOAD_BYTES} bytes")
    return bytes(body)


@router.post(
    "/assets",
    status_code=201,
    response_model=SlickDetail,
    responses={409: {"model": ApiError}, 413: {"model": ApiError}, 415: {"model": ApiError}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/geo+json": {"schema": {"type": "object"}}},
        }
    },
)
def upload_slick(
    case_id: uuid.UUID,
    response: Response,
    slicks: Service,
    body: Annotated[bytes, Depends(upload_body)],
    kind: Literal["slick_geojson"],  # other asset kinds arrive with their modules
    data_mode: DataMode,
    provider: Text_ | None = None,
    product_id: Text_ | None = None,
    license: Text_ | None = None,
    sha256: Sha256 | None = None,
) -> SlickDetail:
    slick = slicks.intake(
        case_id, body, Provenance(data_mode, provider, product_id, license, sha256)
    )
    response.headers["Location"] = f"/api/v1/cases/{case_id}/slicks/{slick.id}"
    return slick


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
