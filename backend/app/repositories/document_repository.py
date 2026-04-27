"""Document repository with filtered pagination and audit logging."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.document import Document, DocumentStatus
from app.domain.document_access_log import DocumentAccessLog


@dataclass(frozen=True)
class DocumentListFilters:
    patient_id: uuid.UUID
    type: str | None = None
    status: DocumentStatus | None = None
    page: int = 1
    page_size: int = 20


class DocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def find_for_patient(
        self, filters: DocumentListFilters
    ) -> tuple[list[Document], int]:
        base = select(Document).where(Document.patient_id == filters.patient_id)
        if filters.type:
            base = base.where(Document.type == filters.type)
        if filters.status:
            base = base.where(Document.status == filters.status)

        count_q = select(func.count()).select_from(base.subquery())
        total = (await self.session.execute(count_q)).scalar_one()

        items_q = (
            base.order_by(desc(Document.created_at))
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
        items = (await self.session.execute(items_q)).scalars().all()
        return list(items), total

    async def find_one_for_patient(
        self, doc_id: uuid.UUID, patient_id: uuid.UUID
    ) -> Document | None:
        result = await self.session.execute(
            select(Document).where(
                Document.id == doc_id, Document.patient_id == patient_id
            )
        )
        return result.scalar_one_or_none()

    async def find_by_id(self, doc_id: uuid.UUID) -> Document | None:
        return await self.session.get(Document, doc_id)

    async def log_access(
        self,
        *,
        document_id: uuid.UUID,
        patient_id: uuid.UUID,
        action: str,
        ip_address: str | None,
        user_agent: str | None,
        success: bool = True,
        denial_reason: str | None = None,
    ) -> None:
        self.session.add(
            DocumentAccessLog(
                document_id=document_id,
                patient_id=patient_id,
                action=action,
                ip_address=ip_address,
                user_agent=user_agent,
                success=success,
                denial_reason=denial_reason,
            )
        )
        # Audit writes are flushed with the caller's transaction.
