"""Dialect-portable column types.

Keeping a single definition of UUID/JSON types that work on both
Postgres (the production target) and SQLite (the test suite) avoids
duplicating the compatibility layer across entity files.
"""
from __future__ import annotations

import uuid as _uuid

from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.types import CHAR, JSON, TypeDecorator


class UUIDType(TypeDecorator):  # type: ignore[type-arg]
    """Native UUID on Postgres, CHAR(36) elsewhere."""

    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):  # type: ignore[no-untyped-def]
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value, dialect):  # type: ignore[no-untyped-def]
        if value is None or dialect.name == "postgresql":
            return value
        return str(value)

    def process_result_value(self, value, dialect):  # type: ignore[no-untyped-def]
        if value is None:
            return None
        if isinstance(value, _uuid.UUID):
            return value
        return _uuid.UUID(value)


# JSONB on Postgres, generic JSON (stored as TEXT) elsewhere.
JSONType = JSON().with_variant(JSONB(), "postgresql")
