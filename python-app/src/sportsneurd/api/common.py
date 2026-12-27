"""Shared FastAPI validation and error responses."""

import logging
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from sportsneurd.domain.errors import (
    ConflictError,
    NotFoundError,
    RepositoryError,
    SimulationCancelled,
    SportsneurdError,
    ValidationError,
)

logger = logging.getLogger(__name__)


def _field_name(location: tuple[object, ...]) -> str:
    parts = [str(part) for part in location if part not in {"body", "query", "path"}]
    return ".".join(parts) or "request"


def _validation_details(error: RequestValidationError) -> list[dict[str, str]]:
    details = []
    for item in error.errors():
        message = str(item["msg"]).removeprefix("Value error, ")
        details.append({"field": _field_name(tuple(item["loc"])), "message": message})
    return details


def _log_bad_request(request: Request, reason: str) -> None:
    logger.warning(
        "Bad request method=%s path=%s correlation_id=%s reason=%s",
        request.method,
        request.url.path,
        request.headers.get("x-correlation-id"),
        reason,
    )


def unknown_query_parameters(allowed: set[str]) -> Callable[[Request], None]:
    def validate(request: Request) -> None:
        unknown = set(request.query_params).difference(allowed)
        if unknown:
            raise ValidationError(
                f"unknown query parameter(s): {', '.join(sorted(unknown))}"
            )

    return validate


class UnhandledErrorMiddleware:
    """Turn unexpected exceptions into a JSON 500 inside the CORS layer.

    Starlette's outermost error handler replies without CORS headers, so the browser
    blocks the response and reports a network failure. Installed inside CORSMiddleware,
    this response keeps its headers and carries the error message.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as error:
            logger.exception("unhandled error path=%s", scope.get("path"))
            if started:
                raise
            response = JSONResponse(
                status_code=500,
                content={
                    "code": "internal_error",
                    "message": f"{type(error).__name__}: {error}",
                    "details": [],
                    "correlationId": _correlation_id(scope),
                },
            )
            await response(scope, receive, send)


def _correlation_id(scope: Scope) -> str | None:
    for key, value in scope.get("headers", []):
        if key.lower() == b"x-correlation-id":
            return value.decode("latin-1")
    return None


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(SportsneurdError)
    async def sportsneurd_error_handler(
        request: Request, error: SportsneurdError
    ) -> JSONResponse:
        if isinstance(error, ValidationError):
            status = 400
            _log_bad_request(request, str(error))
        elif isinstance(error, NotFoundError):
            status = 404
        elif isinstance(error, ConflictError):
            status = 409
        elif isinstance(error, SimulationCancelled):
            status = 409
        elif isinstance(error, RepositoryError):
            status = 500
        else:
            status = 500
        return JSONResponse(
            status_code=status,
            content={
                "code": error.code,
                "message": str(error),
                "details": [],
                "correlationId": request.headers.get("x-correlation-id"),
            },
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        details = _validation_details(error)
        summary = "; ".join(f"{d['field']}: {d['message']}" for d in details)
        _log_bad_request(request, summary)
        return JSONResponse(
            status_code=400,
            content={
                "code": "invalid_request",
                "message": f"request validation failed: {summary}",
                "details": details,
                "correlationId": request.headers.get("x-correlation-id"),
            },
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(
        request: Request, error: Exception
    ) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={
                "code": "internal_error",
                "message": "internal server error",
                "details": [],
                "correlationId": request.headers.get("x-correlation-id"),
            },
        )
