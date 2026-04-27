"""Middleware: request ID propagation and access logging."""
from __future__ import annotations

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_REQUEST_ID_HEADER = "X-Request-Id"
_logger = logging.getLogger("http")


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Assign or propagate an X-Request-Id and log every request.

    The request id is echoed in responses and in the error envelope,
    which makes supporting a user with "I got an error at 14:23" trivially
    greppable.
    """

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        rid = request.headers.get(_REQUEST_ID_HEADER) or str(uuid.uuid4())
        request.state.request_id = rid

        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            _logger.exception(
                "%s %s failed after %dms [rid=%s]",
                request.method,
                request.url.path,
                elapsed_ms,
                rid,
            )
            raise

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        response.headers[_REQUEST_ID_HEADER] = rid
        _logger.info(
            "%s %s %d %dms [rid=%s]",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            rid,
        )
        return response
