"""Liveness and readiness probes."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import DbSessionDep

router = APIRouter(prefix="/health", tags=["Health"])


@router.get(
    "",
    summary="Liveness probe",
    description="Always returns 200 while the process is running.",
)
async def liveness() -> dict[str, Any]:
    return {"status": "ok", "timestamp": datetime.now(UTC).isoformat()}


@router.get(
    "/ready",
    summary="Readiness probe",
    description="Returns 200 only when the database is reachable.",
)
async def readiness(session: DbSessionDep) -> dict[str, Any]:
    database: str = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        database = "error"
    return {
        "status": "ok" if database == "ok" else "degraded",
        "dependencies": {"database": database},
    }
