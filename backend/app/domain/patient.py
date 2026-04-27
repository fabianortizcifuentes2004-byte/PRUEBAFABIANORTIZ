"""Patient aggregate root.

Patients authenticate with their national ID (cedula) and receive an
OTP by email each time they request access. The persistent
`password_hash` column is kept as a forward-looking slot for service
or admin accounts; it is not used in the current OTP flow.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base
from app.db.types import UUIDType

if TYPE_CHECKING:
    from app.domain.document import Document
    from app.domain.temporary_password import TemporaryPassword


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (
        Index("ix_patients_cedula", "cedula", unique=True),
        Index("ix_patients_email", "email"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(), primary_key=True, default=uuid.uuid4
    )
    cedula: Mapped[str] = mapped_column(String(32), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    documents: Mapped[list["Document"]] = relationship(
        back_populates="patient", cascade="all, delete-orphan"
    )
    temporary_passwords: Mapped[list["TemporaryPassword"]] = relationship(
        back_populates="patient", cascade="all, delete-orphan"
    )

    # ── Domain behaviour ──────────────────────────────────────────

    def is_locked(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        locked_until = _ensure_aware(self.locked_until)
        return locked_until is not None and locked_until > now

    def register_failed_attempt(self, max_attempts: int, lockout_minutes: int) -> None:
        self.failed_login_attempts += 1
        if self.failed_login_attempts >= max_attempts:
            from datetime import timedelta

            self.locked_until = datetime.now(UTC) + timedelta(minutes=lockout_minutes)

    def reset_login_attempts(self) -> None:
        self.failed_login_attempts = 0
        self.locked_until = None


def _ensure_aware(dt: datetime | None) -> datetime | None:
    """Normalise a datetime to UTC-aware.

    SQLAlchemy + Postgres return tz-aware datetimes, but SQLite strips
    the timezone on read. Coercing to UTC-aware here keeps the domain
    comparisons correct on both backends.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt
