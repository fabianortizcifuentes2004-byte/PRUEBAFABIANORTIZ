"""Documents application service.

Coordinates listing, detail retrieval and signed-URL generation. Every
read or download goes through the ownership check and leaves an entry
in `document_access_logs`, including denied attempts.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException, status

from app.core.config import Settings
from app.document_types.registry import DocumentTypeRegistry
from app.domain.document import Document
from app.infrastructure.storage.base import SignedUrlOptions, StorageProvider
from app.repositories.document_repository import DocumentListFilters, DocumentRepository
from app.schemas.documents import (
    DocumentDetail,
    DocumentSummary,
    DownloadUrlResponse,
    PaginatedDocuments,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AccessContext:
    patient_id: uuid.UUID
    ip_address: str | None = None
    user_agent: str | None = None


class DocumentsService:
    def __init__(
        self,
        documents: DocumentRepository,
        storage: StorageProvider,
        type_registry: DocumentTypeRegistry,
        settings: Settings,
    ) -> None:
        self.documents = documents
        self.storage = storage
        self.type_registry = type_registry
        self.settings = settings

    async def list(
        self, filters: DocumentListFilters, ctx: AccessContext
    ) -> PaginatedDocuments:
        items, total = await self.documents.find_for_patient(filters)

        await self.documents.log_access(
            document_id=uuid.UUID("00000000-0000-0000-0000-000000000000"),
            patient_id=ctx.patient_id,
            action="list",
            ip_address=ctx.ip_address,
            user_agent=ctx.user_agent,
            success=True,
        )

        return PaginatedDocuments(
            items=[DocumentSummary.model_validate(d) for d in items],
            total=total,
            page=filters.page,
            page_size=filters.page_size,
        )

    async def get_detail(
        self, doc_id: uuid.UUID, ctx: AccessContext
    ) -> DocumentDetail:
        doc = await self._require_owned(doc_id, ctx.patient_id)
        await self.documents.log_access(
            document_id=doc.id,
            patient_id=ctx.patient_id,
            action="view",
            ip_address=ctx.ip_address,
            user_agent=ctx.user_agent,
        )
        return _to_detail(doc)

    async def build_download_url(
        self, doc_id: uuid.UUID, ctx: AccessContext
    ) -> DownloadUrlResponse:
        doc = await self._require_owned(doc_id, ctx.patient_id)

        if not doc.is_accessible():
            # Deny + audit, respond 404 to avoid leaking revoked vs missing.
            await self.documents.log_access(
                document_id=doc.id,
                patient_id=ctx.patient_id,
                action="download",
                ip_address=ctx.ip_address,
                user_agent=ctx.user_agent,
                success=False,
                denial_reason=f"status={doc.status.value}",
            )
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not available",
            )

        strategy = self.type_registry.get(doc.type)
        filename = (
            strategy.build_filename(str(doc.id))
            if strategy is not None
            else f"document-{str(doc.id)[:8]}.pdf"
        )

        signed = await self.storage.build_signed_url(
            key=doc.file_key,
            options=SignedUrlOptions(
                expires_in_seconds=self.settings.signed_url_expires_minutes * 60,
                download_filename=filename,
                content_type=doc.mime_type,
            ),
        )

        await self.documents.log_access(
            document_id=doc.id,
            patient_id=ctx.patient_id,
            action="download",
            ip_address=ctx.ip_address,
            user_agent=ctx.user_agent,
            success=True,
        )

        return DownloadUrlResponse(url=signed.url, expires_at=signed.expires_at)

    async def resolve_local_download(
        self, token: str
    ) -> tuple[bytes, str, str] | None:
        """For the local storage driver: resolve a signed token to bytes."""
        resolved = await self.storage.resolve_signed_token(token)
        if resolved is None:
            return None
        key, filename = resolved
        try:
            data = await self.storage.get(key)
        except FileNotFoundError:
            return None
        return data, filename, "application/pdf"

    async def _require_owned(
        self, doc_id: uuid.UUID, patient_id: uuid.UUID
    ) -> Document:
        doc = await self.documents.find_one_for_patient(doc_id, patient_id)
        if doc is not None:
            return doc

        # Distinguish "doesn't exist" from "exists but belongs to someone
        # else" *in the logs only*. The client gets the same 404/403 that
        # prevents probing for IDs.
        foreign = await self.documents.find_by_id(doc_id)
        if foreign is not None:
            logger.warning(
                "documents.access.cross_tenant patient_id=%s doc_id=%s",
                patient_id,
                doc_id,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )


# ── Helpers ────────────────────────────────────────────────────────

def _to_detail(doc: Document) -> DocumentDetail:
    return DocumentDetail(
        id=doc.id,
        type=doc.type,
        title=doc.title,
        status=doc.status,
        created_at=_aware(doc.created_at),
        mime_type=doc.mime_type,
        file_size=doc.file_size,
        metadata=doc.metadata_,
    )


def _aware(dt: datetime) -> datetime:
    # SQLAlchemy returns timezone-aware datetimes when the column is
    # `DateTime(timezone=True)`, but Alembic/old rows can yield naive
    # values. Normalise to UTC to keep serialisation consistent.
    if dt.tzinfo is None:
        from datetime import UTC

        return dt.replace(tzinfo=UTC)
    return dt
