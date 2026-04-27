"""Pytest configuration and shared fixtures."""
from __future__ import annotations

import os

# Provide sane defaults for env vars before any app import so that
# pydantic-settings doesn't trip during test collection.
os.environ.setdefault("JWT_SECRET", "x" * 40)
os.environ.setdefault(
    "DATABASE_URL", "sqlite+aiosqlite:///:memory:"
)
os.environ.setdefault(
    "DATABASE_URL_SYNC", "sqlite:///:memory:"
)
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("MAIL_HOST", "localhost")
os.environ.setdefault("MAIL_FROM_ADDRESS", "no-reply@test.local")
