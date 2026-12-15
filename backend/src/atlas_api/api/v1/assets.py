import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from atlas_api.db import get_session
from atlas_api.errors import Rejected
from atlas_api.models import DataMode
from atlas_api.schemas.ais import AisAssetDetail
from atlas_api.schemas.common import ApiError, Sha256, Text_
from atlas_api.schemas.detection import SarAssetDetail
from atlas_api.schemas.forcing import ForcingAssetDetail
from atlas_api.schemas.slicks import SlickDetail
from atlas_api.services import detection
from atlas_api.services.ais import AisService
from atlas_api.services.forcing import ForcingService
from atlas_api.services.slicks import Provenance, SlickService

Kind = Literal["slick_geojson", "forcing_nc", "ais_csv", "sar_geotiff"]  # other asset kinds arrive with their modules

# Requiring a non-simple media type means a browser cannot send these cross-origin without a
# preflight request, which CORS refuses.
UPLOADS = {
    "slick_geojson": (("application/geo+json", "application/json"), 5 * 1024 * 1024),
    "forcing_nc": (("application/x-netcdf", "application/netcdf"), 64 * 1024 * 1024),
    "ais_csv": (("text/csv",), 20 * 1024 * 1024),
    "sar_geotiff": (("image/tiff",), 64 * 1024 * 1024),
}

router = APIRouter(prefix="/cases/{case_id}", tags=["assets"])


async def upload_body(request: Request, kind: Kind) -> bytes:
    """The raw request body, read no further than the size limit for its kind."""
    types, limit = UPLOADS[kind]
    if request.headers.get("content-type", "").split(";")[0].strip().lower() not in types:
        raise Rejected(415, "unsupported_media_type", f"send {types[0]}")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise Rejected(413, "payload_too_large", f"limit is {limit} bytes")
    return bytes(body)


@router.post(
    "/assets",
    status_code=201,
    response_model=SlickDetail | ForcingAssetDetail | AisAssetDetail | SarAssetDetail,
    responses={code: {"model": ApiError} for code in (404, 409, 413, 415, 422, 503)},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/geo+json": {"schema": {"type": "object"}},
                "application/x-netcdf": {"schema": {"type": "string", "format": "binary"}},
                "text/csv": {"schema": {"type": "string"}},
                "image/tiff": {"schema": {"type": "string", "format": "binary"}},
            },
        }
    },
)
def upload_asset(
    case_id: uuid.UUID,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    body: Annotated[bytes, Depends(upload_body)],
    kind: Kind,
    data_mode: DataMode,
    provider: Text_ | None = None,
    product_id: Text_ | None = None,
    license: Text_ | None = None,
    sha256: Sha256 | None = None,
) -> SlickDetail | ForcingAssetDetail | AisAssetDetail | SarAssetDetail:
    store = request.app.state.artifacts
    provenance = Provenance(data_mode, provider, product_id, license, sha256)
    if kind == "sar_geotiff":
        return detection.intake(session, store, case_id, body, provenance)
    if kind == "ais_csv":
        return AisService(session, store).intake(case_id, body, provenance)
    if kind == "forcing_nc":
        return ForcingService(session, store).intake(case_id, body, provenance)
    slick = SlickService(session, store).intake(case_id, body, provenance)
    response.headers["Location"] = f"/api/v1/cases/{case_id}/slicks/{slick.id}"
    return slick
