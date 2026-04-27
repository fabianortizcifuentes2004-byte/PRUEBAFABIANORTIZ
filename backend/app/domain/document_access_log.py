"""Append-only audit trail of document access.

Healthcare regulations (HIPAA in the US, Ley 1581 in Colombia, GDPR in
the EU) require that every view or download of a clinical document is
traceable. This table is written to but never updated or deleted from
by the application layer.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base
from app.db.types import UUIDType


class DocumentAccessLog(Base):
    __tablename__ = "document_access_logs"
    __table_args__ = (
        Index("ix_access_logs_document", "document_id"),
        Index("ix_access_logs_patient", "patient_id"),
        Index("ix_access_logs_created", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(), primary_key=True, default=uuid.uuid4
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUIDType(), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    denial_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
