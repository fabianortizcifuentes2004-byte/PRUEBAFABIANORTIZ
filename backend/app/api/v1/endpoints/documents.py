"""Documents endpoints: list, detail, download URL, stream-by-token."""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from fastapi.responses import Response

from app.api.deps import CurrentPatient, DocumentsServiceDep
from app.domain.document import DocumentStatus
from app.repositories.document_repository import DocumentListFilters
from app.schemas.documents import (
    DocumentDetail,
    DownloadUrlResponse,
    PaginatedDocuments,
)
from app.services.documents_service import AccessContext

router = APIRouter(prefix="/documents", tags=["Documents"])


def _build_context(request: Request, patient_id: uuid.UUID) -> AccessContext:
    return AccessContext(
        patient_id=patient_id,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


@router.get(
    "",
    response_model=PaginatedDocuments,
    summary="List documents of the authenticated patient",
)
async def list_documents(
    request: Request,
    patient: CurrentPatient,
    service: DocumentsServiceDep,
    type: Annotated[  # noqa: A002 — mirrors the query parameter name
        str | None, Query(description="Filter by document type code.")
    ] = None,
    status_filter: Annotated[
        DocumentStatus | None,
        Query(alias="status", description="Filter by lifecycle status."),
    ] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedDocuments:
    filters = DocumentListFilters(
        patient_id=patient.id,
        type=type,
        status=status_filter,
        page=page,
        page_size=page_size,
    )
    return await service.list(filters, _build_context(request, patient.id))


@router.get(
    "/download/{token}",
    summary="Stream a file by signed token (internal redirect target)",
    description=(
        "Consumers should not call this directly — use GET "
        "/documents/{id}/download to obtain a valid signed URL. Tokens "
        "are single-resource, time-limited and authenticated via HMAC."
    ),
    response_class=Response,
)
async def stream_by_token(
    service: DocumentsServiceDep,
    token: Annotated[str, Path()],
) -> Response:
    resolved = await service.resolve_local_download(token)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or expired download link",
        )
    data, filename, mime = resolved
    return Response(
        content=data,
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get(
    "/{document_id}",
    response_model=DocumentDetail,
    summary="Get document detail (incl. metadata)",
    responses={
        403: {"description": "Not the document owner"},
        404: {"description": "Not found"},
    },
)
async def get_document_detail(
    request: Request,
    patient: CurrentPatient,
    service: DocumentsServiceDep,
    document_id: Annotated[uuid.UUID, Path()],
) -> DocumentDetail:
    return await service.get_detail(
        document_id, _build_context(request, patient.id)
    )


@router.get(
    "/{document_id}/download",
    response_model=DownloadUrlResponse,
    summary="Obtain a short-lived signed download URL",
    description=(
        "The returned URL is HMAC-signed and time-limited. It does not "
        "contain the JWT — it can therefore be passed to a browser "
        "download without leaking the session token."
    ),
    responses={
        403: {"description": "Not the document owner"},
        404: {"description": "Not found or not available"},
    },
)
async def get_download_url(
    request: Request,
    patient: CurrentPatient,
    service: DocumentsServiceDep,
    document_id: Annotated[uuid.UUID, Path()],
) -> DownloadUrlResponse:
    return await service.build_download_url(
        document_id, _build_context(request, patient.id)
    )
