from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from atlas_api.api.v1 import assets, cases, health, preflight, slicks
from atlas_api.config import Settings, get_settings
from atlas_api.db import make_engine, make_probe_engine
from atlas_api.errors import install_error_handlers
from atlas_api.storage import LocalArtifactStore


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        app.state.engine.dispose()

    app = FastAPI(title="ATLAS API", version="0.1.0", lifespan=lifespan)
    app.state.engine = make_engine(settings)
    app.state.probe_engine = make_probe_engine(settings)
    app.state.artifacts = LocalArtifactStore(settings.artifact_root)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET"],
        allow_headers=[],
    )
    install_error_handlers(app)
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(cases.router, prefix="/api/v1")
    for module in (assets, slicks, preflight):
        app.include_router(module.router, prefix="/api/v1")
    return app


app = create_app()
