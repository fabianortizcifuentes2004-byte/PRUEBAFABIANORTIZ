"""Pydantic schemas for the documents endpoints."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.document import DocumentStatus


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: str
    title: str
    status: DocumentStatus
    created_at: datetime


class DocumentDetail(DocumentSummary):
    mime_type: str
    file_size: int | None = None
    # The ORM column is `metadata_`; we expose it as `metadata` on the wire.
    metadata: dict[str, Any] = Field(default_factory=dict)


class PaginatedDocuments(BaseModel):
    items: list[DocumentSummary]
    total: int
    page: int
    page_size: int


class DownloadUrlResponse(BaseModel):
    url: str
    expires_at: datetime
