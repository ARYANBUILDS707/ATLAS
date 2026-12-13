import logging
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from atlas_api.config import Settings

logger = logging.getLogger("atlas_api")


def _connect_args(settings: Settings) -> dict[str, object]:
    timeout = settings.db_connect_timeout_seconds
    return {"connect_timeout": timeout, "options": f"-c statement_timeout={timeout * 1000}"}


def make_engine(settings: Settings) -> Engine:
    """Pooled engine for application sessions. Does not connect until first use."""
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_timeout=settings.db_connect_timeout_seconds,
        # Return timestamptz values in UTC regardless of server configuration.
        connect_args={
            "connect_timeout": settings.db_connect_timeout_seconds,
            "options": "-c timezone=UTC",
        },
    )


def make_probe_engine(settings: Settings) -> Engine:
    """Unpooled engine so every readiness check opens a real, time-bounded connection."""
    return create_engine(
        settings.database_url, poolclass=NullPool, connect_args=_connect_args(settings)
    )


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


def probe(engine: Engine) -> dict[str, str]:
    """Check database connectivity, then PostGIS. Raises nothing."""
    checks = {"database": "unavailable", "postgis": "unavailable"}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            checks["database"] = "ok"
            connection.execute(text("SELECT PostGIS_Full_Version()"))
            checks["postgis"] = "ok"
    except Exception as error:  # report status only; messages may contain connection details
        logger.warning("readiness check failed: %s", type(error).__name__)
    return checks
