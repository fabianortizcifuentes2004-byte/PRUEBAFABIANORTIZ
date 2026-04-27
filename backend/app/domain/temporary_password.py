"""Hashed one-time password issued to a patient.

Only the bcrypt hash lives in the database; the plaintext is delivered
once via email and then irrecoverable. `used_at` enforces single-use
semantics; `invalidated_at` is set on every older code when a new one
is issued, so only the most recent code is ever valid.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base
from app.db.types import UUIDType

if TYPE_CHECKING:
    from app.domain.patient import Patient


class TemporaryPassword(Base):
    __tablename__ = "temporary_passwords"
    __table_args__ = (
        Index("ix_temp_passwords_patient_active", "patient_id", "used_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(), primary_key=True, default=uuid.uuid4
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(),
        ForeignKey("patients.id", ondelete="CASCADE"),
        nullable=False,
    )
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    request_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    patient: Mapped["Patient"] = relationship(back_populates="temporary_passwords")

    # ── Domain behaviour ──────────────────────────────────────────

    def is_valid(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        expires_at = self.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        return (
            self.used_at is None
            and self.invalidated_at is None
            and expires_at > now
        )

    def mark_used(self, now: datetime | None = None) -> None:
        self.used_at = now or datetime.now(UTC)

    def invalidate(self, now: datetime | None = None) -> None:
        self.invalidated_at = now or datetime.now(UTC)
