import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import Error, OperationalError
from psycopg.errors import DeadlockDetected, SerializationFailure
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException

from app.api.validation import validation_message
from app.models.errors import (
    ApplicationError,
    Conflict,
    Forbidden,
    InvalidInput,
    NotFound,
    Unauthenticated,
)

logger = logging.getLogger(__name__)
statuses = {
    InvalidInput: 422,
    Unauthenticated: 401,
    Forbidden: 403,
    NotFound: 404,
    Conflict: 409,
}


def error_response(
    status: int, code: str, message: str, headers: dict | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status, content={"error": {"code": code, "message": message}}, headers=headers
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApplicationError)
    async def application_error(request: Request, error: ApplicationError) -> JSONResponse:
        status = statuses.get(type(error), 500)
        headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
        if status >= 500:
            logger.warning("Application error %s in %s", error.code, request.method)
        return error_response(status, error.code, str(error), headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError) -> JSONResponse:
        messages = [validation_message(item) for item in error.errors()[:10]]
        return error_response(422, "validation_error", " ".join(dict.fromkeys(messages)))

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, error: HTTPException) -> JSONResponse:
        message = error.detail if isinstance(error.detail, str) else "Request failed."
        return error_response(error.status_code, "http_error", message, error.headers)

    @app.exception_handler(SerializationFailure)
    @app.exception_handler(DeadlockDetected)
    async def transaction_conflict(_request: Request, _error: Error) -> JSONResponse:
        return error_response(
            503,
            "transaction_retry",
            "The operation was rolled back. Retry the whole request.",
            {"Retry-After": "1"},
        )

    @app.exception_handler(Error)
    async def database_error(request: Request, error: Error) -> JSONResponse:
        code = error.sqlstate
        if code in {"P0002", "P1001", "P1002", "P1003"}:
            status, name = {
                "P0002": (404, "not_found"),
                "P1001": (409, "conflict"),
                "P1002": (422, "invalid_input"),
                "P1003": (403, "forbidden"),
            }[code]
            return error_response(status, name, error.diag.message_primary)
        if code == "23P01":
            return error_response(
                409, "room_schedule_conflict", "This room already has a talk in that interval."
            )
        if code == "23505":
            return error_response(
                409, "conflict", "An object with these unique values already exists."
            )
        if code == "23503":
            return error_response(
                409, "reference_conflict", "A related record is missing or still in use."
            )
        if code in {"23502", "23514", "22001", "22003"}:
            return error_response(422, "invalid_input", "The values violate a data constraint.")
        logger.error("Unhandled database error %s in %s", code, request.method)
        return error_response(500, "internal_error", "An internal error occurred.")

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(OperationalError)
    async def database_unavailable(request: Request, error: Exception) -> JSONResponse:
        logger.warning("Database error %s in %s", type(error).__name__, request.method)
        return error_response(
            503, "database_unavailable", "The database is temporarily unavailable."
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
        logger.error("Unhandled %s in %s", type(error).__name__, request.method)
        return error_response(500, "internal_error", "An internal error occurred.")
