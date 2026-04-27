"""Unit tests for DocumentsService."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.core.config import Settings
from app.document_types.builtin import register_all
from app.document_types.registry import DocumentTypeRegistry
from app.domain.document import Document, DocumentStatus
from app.infrastructure.storage.base import (
    SignedUrlOptions,
    SignedUrlResult,
    StorageProvider,
)
from app.repositories.document_repository import DocumentListFilters
from app.services.documents_service import AccessContext, DocumentsService


# ── Fakes ────────────────────────────────────────────────────────

class _FakeDocRepo:
    def __init__(self) -> None:
        self.docs: list[Document] = []
        self.access_logs: list[dict[str, object]] = []

    async def find_for_patient(
        self, filters: DocumentListFilters
    ) -> tuple[list[Document], int]:
        rows = [d for d in self.docs if d.patient_id == filters.patient_id]
        if filters.type:
            rows = [d for d in rows if d.type == filters.type]
        if filters.status:
            rows = [d for d in rows if d.status == filters.status]
        start = (filters.page - 1) * filters.page_size
        return rows[start : start + filters.page_size], len(rows)

    async def find_one_for_patient(
        self, doc_id: uuid.UUID, patient_id: uuid.UUID
    ) -> Document | None:
        return next(
            (
                d
                for d in self.docs
                if d.id == doc_id and d.patient_id == patient_id
            ),
            None,
        )

    async def find_by_id(self, doc_id: uuid.UUID) -> Document | None:
        return next((d for d in self.docs if d.id == doc_id), None)

    async def log_access(self, **kwargs: object) -> None:
        self.access_logs.append(kwargs)


@dataclass
class _FakeStorage(StorageProvider):
    last_key: str = ""
    last_options: SignedUrlOptions | None = None

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        return None

    async def get(self, key: str) -> bytes:
        return b""

    async def exists(self, key: str) -> bool:
        return True

    async def delete(self, key: str) -> None:
        return None

    async def build_signed_url(
        self, key: str, options: SignedUrlOptions
    ) -> SignedUrlResult:
        self.last_key = key
        self.last_options = options
        return SignedUrlResult(
            url=f"/signed/{key}",
            expires_at=datetime.now(UTC),
        )


# ── Helpers ──────────────────────────────────────────────────────

def _settings() -> Settings:
    return Settings(
        jwt_secret=SecretStr("x" * 40),
        signed_url_expires_minutes=5,
        mail_from_address="x@x.com",
    )


def _service() -> tuple[DocumentsService, _FakeDocRepo, _FakeStorage]:
    repo = _FakeDocRepo()
    storage = _FakeStorage()
    registry = DocumentTypeRegistry()
    register_all(registry)
    service = DocumentsService(repo, storage, registry, _settings())  # type: ignore[arg-type]
    return service, repo, storage


def _build_doc(
    patient_id: uuid.UUID,
    *,
    status: DocumentStatus = DocumentStatus.ACTIVE,
    type_: str = "medical-concept",
) -> Document:
    return Document(
        id=uuid.uuid4(),
        patient_id=patient_id,
        type=type_,
        title="Demo",
        status=status,
        file_key=f"{patient_id}/demo.pdf",
        mime_type="application/pdf",
        file_size=1024,
        metadata_={"physician": "Dra. X"},
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


# ── Tests ────────────────────────────────────────────────────────

async def test_list_returns_paginated_summary() -> None:
    service, repo, _ = _service()
    pid = uuid.uuid4()
    repo.docs.append(_build_doc(pid))
    repo.docs.append(_build_doc(pid, type_="paraclinical"))

    res = await service.list(
        DocumentListFilters(patient_id=pid, page=1, page_size=20),
        AccessContext(patient_id=pid),
    )

    assert len(res.items) == 2
    assert res.total == 2
    assert any(e["action"] == "list" for e in repo.access_logs)


async def test_detail_returns_metadata_for_owned_document() -> None:
    service, repo, _ = _service()
    pid = uuid.uuid4()
    doc = _build_doc(pid)
    repo.docs.append(doc)

    res = await service.get_detail(doc.id, AccessContext(patient_id=pid))
    assert res.id == doc.id
    assert res.metadata == {"physician": "Dra. X"}


async def test_detail_returns_404_for_missing_document() -> None:
    service, _, _ = _service()
    with pytest.raises(HTTPException) as exc:
        await service.get_detail(
            uuid.uuid4(), AccessContext(patient_id=uuid.uuid4())
        )
    assert exc.value.status_code == 404


async def test_detail_returns_403_for_foreign_document() -> None:
    service, repo, _ = _service()
    owner = uuid.uuid4()
    intruder = uuid.uuid4()
    doc = _build_doc(owner)
    repo.docs.append(doc)

    with pytest.raises(HTTPException) as exc:
        await service.get_detail(doc.id, AccessContext(patient_id=intruder))
    assert exc.value.status_code == 403


async def test_download_url_uses_strategy_filename() -> None:
    service, repo, storage = _service()
    pid = uuid.uuid4()
    doc = _build_doc(pid, type_="medical-concept")
    repo.docs.append(doc)

    res = await service.build_download_url(doc.id, AccessContext(patient_id=pid))

    assert res.url.startswith("/signed/")
    assert storage.last_options is not None
    assert storage.last_options.download_filename.startswith("concepto-medico-")
    assert storage.last_options.expires_in_seconds == 300  # 5 min * 60


async def test_download_refuses_revoked_document() -> None:
    service, repo, storage = _service()
    pid = uuid.uuid4()
    doc = _build_doc(pid, status=DocumentStatus.REVOKED)
    repo.docs.append(doc)

    with pytest.raises(HTTPException) as exc:
        await service.build_download_url(doc.id, AccessContext(patient_id=pid))

    assert exc.value.status_code == 404
    assert storage.last_key == ""  # signed URL was never built
    # Denial must be recorded for the audit trail.
    denied = [
        e
        for e in repo.access_logs
        if e["action"] == "download" and e["success"] is False
    ]
    assert len(denied) == 1
    assert "status=revoked" in str(denied[0]["denial_reason"])
