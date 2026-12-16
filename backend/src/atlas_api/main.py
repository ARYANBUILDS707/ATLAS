import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from atlas_api.api.v1 import assets, cases, evaluation, health, preflight, runs, slicks
from atlas_api.config import Settings, get_settings
from atlas_api.db import make_engine, make_probe_engine
from atlas_api.errors import error_response, install_error_handlers
from atlas_api.executor import ProcessPoolJobExecutor
from atlas_api.services.eligibility import RunRefused
from atlas_api.schemas.common import ErrorDetail
from atlas_api.storage import LocalArtifactStore

logger = logging.getLogger("atlas_api")


async def _refused(request: Request, error: RunRefused) -> JSONResponse:
    reason = "SLICK_NOT_ACCEPTED" if error.reason is None else error.reason.value
    return error_response(409, "run_refused", "the observation is not accepted for investigation",
                          [ErrorDetail(field="slick_id", message=reason)])


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            stale = app.state.executor.recover()
            if stale:
                logger.warning("failed %d job(s) interrupted by a restart", stale)
        except Exception as error:  # the API must still start and report readiness
            logger.warning("job recovery skipped: %s", type(error).__name__)
        yield
        app.state.executor.shutdown()
        app.state.engine.dispose()

    app = FastAPI(title="ATLAS API", version="0.1.0", lifespan=lifespan)
    app.state.engine = make_engine(settings)
    app.state.probe_engine = make_probe_engine(settings)
    app.state.settings = settings
    app.state.artifacts = LocalArtifactStore(settings.artifact_root)
    app.state.executor = ProcessPoolJobExecutor(settings, app.state.engine)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    install_error_handlers(app)
    app.add_exception_handler(RunRefused, _refused)
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(cases.router, prefix="/api/v1")
    app.include_router(evaluation.router, prefix="/api/v1")
    for module in (assets, slicks, preflight, runs):
        app.include_router(module.router, prefix="/api/v1")
    return app


app = create_app()
