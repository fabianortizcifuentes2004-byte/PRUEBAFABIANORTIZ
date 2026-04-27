"""Standard error envelope returned by the API.

Every exception is normalised to this shape by the global handler so
clients can parse errors uniformly.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    status_code: int
    error: str = Field(..., description="Machine-readable error name.")
    message: str | list[str]
    path: str
    timestamp: datetime
    request_id: str | None = None
