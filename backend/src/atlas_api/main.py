from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from atlas_api.api.v1 import health
from atlas_api.config import Settings, get_settings
from atlas_api.db import make_engine, make_probe_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        app.state.engine.dispose()

    app = FastAPI(title="ATLAS API", version="0.1.0", lifespan=lifespan)
    app.state.engine = make_engine(settings)
    app.state.probe_engine = make_probe_engine(settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET"],
        allow_headers=[],
    )
    app.include_router(health.router, prefix="/api/v1")
    return app


app = create_app()
