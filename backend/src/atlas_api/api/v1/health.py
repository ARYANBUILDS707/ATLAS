from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from atlas_api.db import probe

router = APIRouter(prefix="/health", tags=["health"])


class Liveness(BaseModel):
    status: str


class Readiness(BaseModel):
    status: str
    checks: dict[str, str]


@router.get("", response_model=Liveness)
async def liveness(response: Response) -> Liveness:
    """Process is up. Never touches the database."""
    response.headers["Cache-Control"] = "no-store"
    return Liveness(status="ok")


@router.get("/ready", response_model=Readiness, responses={503: {"model": Readiness}})
def readiness(request: Request, response: Response) -> Readiness:
    checks = probe(request.app.state.probe_engine)
    ready = all(value == "ok" for value in checks.values())
    response.status_code = 200 if ready else 503
    response.headers["Cache-Control"] = "no-store"
    return Readiness(status="ready" if ready else "not_ready", checks=checks)
