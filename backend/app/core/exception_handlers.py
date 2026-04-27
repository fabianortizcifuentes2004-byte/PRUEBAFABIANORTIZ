"""Global exception handlers.

Normalises every error response into a single shape so clients can
parse errors uniformly. Stack traces are logged but never leaked to
the client body.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


def _envelope(
    *,
    status_code: int,
    error: str,
    message: str | list[str],
    request: Request,
) -> dict[str, Any]:
    return {
        "status_code": status_code,
        "error": error,
        "message": message,
        "path": request.url.path,
        "timestamp": datetime.now(UTC).isoformat(),
        "request_id": getattr(request.state, "request_id", None),
    }


async def _http_exception_handler(
    request: Request, exc: HTTPException
) -> JSONResponse:
    body = _envelope(
        status_code=exc.status_code,
        error=_http_error_name(exc.status_code),
        message=exc.detail if isinstance(exc.detail, (str, list)) else str(exc.detail),
        request=request,
    )
    return JSONResponse(status_code=exc.status_code, content=body)


async def _validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Compact each validation error into a short sentence.
    messages = [
        f"{'.'.join(str(p) for p in err['loc'][1:])}: {err['msg']}"
        for err in exc.errors()
    ]
    body = _envelope(
        status_code=status.HTTP_400_BAD_REQUEST,
        error="ValidationError",
        message=messages,
        request=request,
    )
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=body)


async def _unhandled_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    # Log the full traceback but never ship it to the client.
    logger.exception(
        "unhandled exception on %s %s", request.method, request.url.path
    )
    body = _envelope(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        error="InternalServerError",
        message="Unexpected error",
        request=request,
    )
    return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=body)


def _http_error_name(code: int) -> str:
    return {
        400: "BadRequest",
        401: "Unauthorized",
        403: "Forbidden",
        404: "NotFound",
        409: "Conflict",
        422: "UnprocessableEntity",
        429: "TooManyRequests",
    }.get(code, f"HTTP{code}")


def install_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(HTTPException, _http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(
        RequestValidationError, _validation_exception_handler  # type: ignore[arg-type]
    )
    app.add_exception_handler(Exception, _unhandled_exception_handler)
