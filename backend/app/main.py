"""FastAPI application factory.

Wires together config, logging, document-type registry, rate limiting,
CORS, exception handlers and the API v1 router. The application object
is a module-level singleton so `uvicorn app.main:app` works directly.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exception_handlers import install_exception_handlers
from app.core.logging_config import configure_logging
from app.core.middleware import RequestIdMiddleware
from app.document_types.builtin import register_all as register_builtin_types
from app.document_types.registry import DocumentTypeRegistry


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup/shutdown hooks.

    - Registers the built-in document types into the app-wide registry.
    - Leaves room for attaching warm-up tasks (cache prefill, etc.) later.
    """
    registry = DocumentTypeRegistry()
    register_builtin_types(registry)
    app.state.type_registry = registry
    logging.getLogger(__name__).info(
        "startup.types_registered count=%d", len(registry.list())
    )
    yield
    # Nothing to tear down — the DB engine pool cleans itself up.


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description=(
            "Secure consultation and download of clinical documents for "
            "patients. Authentication is based on one-time passwords "
            "delivered by email."
        ),
        openapi_url=f"{settings.api_v1_prefix}/openapi.json",
        docs_url=f"{settings.api_v1_prefix}/docs",
        redoc_url=f"{settings.api_v1_prefix}/redoc",
        lifespan=lifespan,
    )

    # ── Middleware ────────────────────────────────────────────────
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list or ["*"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Request-Id"],
        expose_headers=["X-Request-Id"],
    )

    # ── Rate limiting ─────────────────────────────────────────────
    limiter = Limiter(
        key_func=get_remote_address,
        default_limits=[settings.rate_limit_default],
    )
    app.state.limiter = limiter

    async def _rate_limit_handler(
        request: Request, exc: RateLimitExceeded  # noqa: ARG001
    ) -> JSONResponse:
        from datetime import UTC, datetime

        return JSONResponse(
            status_code=429,
            content={
                "status_code": 429,
                "error": "TooManyRequests",
                "message": f"Rate limit exceeded: {exc.detail}",
                "path": request.url.path,
                "timestamp": datetime.now(UTC).isoformat(),
                "request_id": getattr(request.state, "request_id", None),
            },
        )

    app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)  # type: ignore[arg-type]

    # ── Exception handlers ────────────────────────────────────────
    install_exception_handlers(app)

    # ── Routes ────────────────────────────────────────────────────
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/", include_in_schema=False)
    async def _root() -> dict[str, str]:
        return {
            "name": settings.app_name,
            "docs": f"{settings.api_v1_prefix}/docs",
        }

    return app


app = create_app()
