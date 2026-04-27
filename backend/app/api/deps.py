"""Shared FastAPI dependencies.

Dependencies are kept thin: each one simply assembles the collaborators
for the service it returns. The request-scoped session flows in from
`get_db_session` and is propagated to every repository.
"""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import decode_access_token
from app.db.session import get_db_session
from app.document_types.registry import DocumentTypeRegistry
from app.domain.patient import Patient
from app.infrastructure.mail.mail_service import MailService
from app.infrastructure.storage.base import StorageProvider
from app.infrastructure.storage.factory import get_storage
from app.repositories.document_repository import DocumentRepository
from app.repositories.patient_repository import PatientRepository
from app.repositories.temporary_password_repository import (
    TemporaryPasswordRepository,
)
from app.services.auth_service import AuthService
from app.services.documents_service import DocumentsService

SettingsDep = Annotated[Settings, Depends(get_settings)]
DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
StorageDep = Annotated[StorageProvider, Depends(get_storage)]

_bearer_scheme = HTTPBearer(
    description="JWT obtained from POST /auth/login",
    auto_error=False,
)


# ── Repository dependencies ───────────────────────────────────────

def get_patient_repository(session: DbSessionDep) -> PatientRepository:
    return PatientRepository(session)


def get_temp_password_repository(
    session: DbSessionDep,
) -> TemporaryPasswordRepository:
    return TemporaryPasswordRepository(session)


def get_document_repository(session: DbSessionDep) -> DocumentRepository:
    return DocumentRepository(session)


PatientRepoDep = Annotated[PatientRepository, Depends(get_patient_repository)]
TempPasswordRepoDep = Annotated[
    TemporaryPasswordRepository, Depends(get_temp_password_repository)
]
DocumentRepoDep = Annotated[DocumentRepository, Depends(get_document_repository)]


# ── Infrastructure dependencies ───────────────────────────────────

def get_mail_service(settings: SettingsDep) -> MailService:
    return MailService(settings)


MailServiceDep = Annotated[MailService, Depends(get_mail_service)]


def get_type_registry(request: Request) -> DocumentTypeRegistry:
    """The registry is built once at startup and stashed on app.state."""
    return request.app.state.type_registry  # type: ignore[no-any-return]


TypeRegistryDep = Annotated[DocumentTypeRegistry, Depends(get_type_registry)]


# ── Service dependencies ──────────────────────────────────────────

def get_auth_service(
    patients: PatientRepoDep,
    temp_passwords: TempPasswordRepoDep,
    mail: MailServiceDep,
    settings: SettingsDep,
) -> AuthService:
    return AuthService(patients, temp_passwords, mail, settings)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_documents_service(
    documents: DocumentRepoDep,
    storage: StorageDep,
    registry: TypeRegistryDep,
    settings: SettingsDep,
) -> DocumentsService:
    return DocumentsService(documents, storage, registry, settings)


DocumentsServiceDep = Annotated[DocumentsService, Depends(get_documents_service)]


# ── Current authenticated user ────────────────────────────────────

async def get_current_patient(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)
    ],
    auth_service: AuthServiceDep,
    settings: SettingsDep,
) -> Patient:
    """Resolve the authenticated patient from the Bearer token.

    Steps:
      1. Require the Authorization header.
      2. Verify signature + audience via python-jose.
      3. Re-fetch the patient from the DB — honours isActive flips and
         avoids needing a token-revocation list.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(
            credentials.credentials,
            settings.jwt_secret.get_secret_value(),
            algorithm=settings.jwt_algorithm,
        )
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    subject = payload.get("sub")
    if not isinstance(subject, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token",
        )

    try:
        patient_id = uuid.UUID(subject)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token",
        ) from exc

    return await auth_service.get_active_patient(patient_id)


CurrentPatient = Annotated[Patient, Depends(get_current_patient)]
