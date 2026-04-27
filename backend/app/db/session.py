"""Async SQLAlchemy engine + session factory.

Using AsyncEngine keeps request handlers non-blocking, which matters
under concurrent load even for a read-heavy API like this one.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings


@lru_cache(maxsize=1)
def get_engine() -> object:
    settings = get_settings()
    return create_async_engine(
        settings.database_url,
        echo=settings.db_echo,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,  # revive dead connections transparently
    )


@lru_cache(maxsize=1)
def get_session_maker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=get_engine(),  # type: ignore[arg-type]
        expire_on_commit=False,
        class_=AsyncSession,
    )


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: yields a session per request, rolls back on error."""
    maker = get_session_maker()
    async with maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def build_sync_engine(settings: Settings | None = None) -> object:
    """Synchronous engine used by Alembic and seed scripts."""
    from sqlalchemy import create_engine

    s = settings or get_settings()
    return create_engine(s.database_url_sync, echo=s.db_echo)
