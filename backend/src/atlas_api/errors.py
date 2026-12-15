"""One error shape for the whole API. Responses never echo input or database messages."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from atlas_api.schemas.common import ApiError, ErrorBody, ErrorDetail

logger = logging.getLogger("atlas_api")


class Rejected(Exception):
    """A request refused with a specific status and code."""

    def __init__(self, status: int, code: str, message: str, field: str | None = None,
                 details: list[tuple[str, str]] | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.field = status, code, message, field
        self.details = details or ([] if field is None else [(field, message)])


class NotFound(Exception):
    def __init__(self, resource: str) -> None:
        self.resource = resource


def error_response(status: int, code: str, message: str, details=()) -> JSONResponse:
    body = ApiError(error=ErrorBody(code=code, message=message, details=list(details)))
    return JSONResponse(body.model_dump(), status_code=status)


async def _validation(request: Request, error: RequestValidationError) -> JSONResponse:
    details = [
        ErrorDetail(field=".".join(str(part) for part in item["loc"]), message=item["msg"])
        for item in error.errors()
    ]
    return error_response(422, "validation_error", "request is invalid", details)


async def _rejected(request: Request, error: Rejected) -> JSONResponse:
    details = [ErrorDetail(field=field, message=message) for field, message in error.details]
    return error_response(error.status, error.code, error.message, details)


async def _not_found(request: Request, error: NotFound) -> JSONResponse:
    return error_response(404, "not_found", f"{error.resource} not found")


async def _conflict(request: Request, error: IntegrityError) -> JSONResponse:
    logger.warning("integrity error: %s", type(error.orig).__name__)
    return error_response(409, "conflict", "the request conflicts with stored data")


async def _unavailable(request: Request, error: Exception) -> JSONResponse:
    logger.warning("database unavailable: %s", type(error).__name__)
    return error_response(503, "database_unavailable", "the database is unavailable")


async def _internal(request: Request, error: Exception) -> JSONResponse:
    logger.error("unhandled error: %s", type(error).__name__)
    return error_response(500, "internal_error", "an internal error occurred")


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation)
    app.add_exception_handler(NotFound, _not_found)
    app.add_exception_handler(Rejected, _rejected)
    app.add_exception_handler(IntegrityError, _conflict)
    app.add_exception_handler(OperationalError, _unavailable)
    app.add_exception_handler(PoolTimeout, _unavailable)
    app.add_exception_handler(Exception, _internal)
