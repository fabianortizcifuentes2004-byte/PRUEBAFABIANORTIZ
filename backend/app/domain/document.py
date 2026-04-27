"""Clinical document entity.

Design decisions:

* `type` is a plain `String(64)`, not a SQL enum. The requirements explicitly
  call for adding new types without schema changes, so the enumerable part of
  the type system lives in application code (see `document_types/`) rather
  than in the database.
* `metadata_` is a JSONB column on Postgres that carries per-type fields
  (lab values, diagnostic codes, etc.). Postgres indexes it and can query
  nested keys, which keeps the schema future-proof without losing
  queryability. On SQLite (tests) it falls back to generic JSON.
* `file_key` is an opaque object identifier in the configured storage
  backend. It is never exposed to clients — the API hands out short-lived
  signed URLs instead.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base
from app.db.types import JSONType, UUIDType

if TYPE_CHECKING:
    from app.domain.patient import Patient


class DocumentStatus(str, enum.Enum):
    PENDING = "pending"
    ACTIVE = "active"
    ARCHIVED = "archived"
    REVOKED = "revoked"


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_patient_created", "patient_id", "created_at"),
        Index("ix_documents_type", "type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(), primary_key=True, default=uuid.uuid4
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(),
        ForeignKey("patients.id", ondelete="CASCADE"),
        nullable=False,
    )
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[DocumentStatus] = mapped_column(
        Enum(
            DocumentStatus,
            name="document_status",
            native_enum=True,
            values_callable=lambda enum: [e.value for e in enum],
        ).with_variant(
            Enum(
                DocumentStatus,
                name="document_status",
                native_enum=False,
                values_callable=lambda enum: [e.value for e in enum],
            ),
            "sqlite",
        ),
        nullable=False,
        default=DocumentStatus.ACTIVE,
    )
    file_key: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(
        String(128), nullable=False, default="application/pdf"
    )
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONType, nullable=False, default=dict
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

    patient: Mapped["Patient"] = relationship(back_populates="documents")

    def is_accessible(self) -> bool:
        return self.status in (DocumentStatus.ACTIVE, DocumentStatus.PENDING)

    def belongs_to(self, patient_id: uuid.UUID) -> bool:
        return self.patient_id == patient_id
