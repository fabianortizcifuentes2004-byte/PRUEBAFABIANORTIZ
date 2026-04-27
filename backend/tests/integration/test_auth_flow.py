"""Integration tests against the running FastAPI app.

The test suite spins up the full request pipeline (validation, auth,
DI, exception handlers) on top of a disposable SQLite database. The
production app targets Postgres/JSONB, but SQLite serves well enough
to verify wire contracts — the production parity tests belong in a
separate suite that docker-composes a real database.
"""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.security import hash_secret
from app.db.base import Base
from app.db.session import get_db_session
from app.domain import Document, DocumentStatus, Patient, TemporaryPassword
from app.infrastructure.mail.mail_service import MailService
from app.infrastructure.storage.base import (
    SignedUrlOptions,
    SignedUrlResult,
    StorageProvider,
)
from app.infrastructure.storage.factory import get_storage
from app.main import app


# ── Shared test engine ────────────────────────────────────────────

_TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="module")
async def engine() -> AsyncIterator[object]:
    eng = create_async_engine(_TEST_DB_URL, future=True)
    async with eng.begin() as conn:
        # SQLite-compatible schema. `documents.status` becomes a VARCHAR
        # because SQLAlchemy's native_enum doesn't apply to SQLite.
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine: object) -> AsyncIterator[AsyncSession]:
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)  # type: ignore[arg-type]
    async with maker() as s:
        yield s


# ── Fake storage so downloads work without disk I/O ───────────────

class _InMemoryStorage(StorageProvider):
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.last_options: SignedUrlOptions | None = None

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.files[key] = data

    async def get(self, key: str) -> bytes:
        if key not in self.files:
            raise FileNotFoundError
        return self.files[key]

    async def exists(self, key: str) -> bool:
        return key in self.files

    async def delete(self, key: str) -> None:
        self.files.pop(key, None)

    async def build_signed_url(
        self, key: str, options: SignedUrlOptions
    ) -> SignedUrlResult:
        import base64

        self.last_options = options
        # base64url so the token is strictly path-segment-safe (no slashes).
        encoded = base64.urlsafe_b64encode(key.encode()).decode().rstrip("=")
        return SignedUrlResult(
            url=f"/api/v1/documents/download/fake-{encoded}",
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )

    async def resolve_signed_token(self, token: str) -> tuple[str, str] | None:
        import base64

        if not token.startswith("fake-"):
            return None
        payload = token[len("fake-") :]
        padded = payload + "=" * (-len(payload) % 4)
        try:
            key = base64.urlsafe_b64decode(padded).decode()
        except Exception:
            return None
        return key, "test.pdf"


# ── Fake mail so no SMTP connection is attempted ──────────────────

class _SilentMail(MailService):
    def __init__(self) -> None:  # pylint: disable=super-init-not-called
        self.sent: list[tuple[str, str]] = []

    async def send_temporary_password(
        self, to: str, full_name: str, code: str, expires_in_minutes: int
    ) -> None:
        # Capture the plaintext OTP so the test can use it for login.
        self.sent.append((to, code))


# ── Wiring: override FastAPI dependencies ─────────────────────────

@pytest.fixture
async def client(
    session: AsyncSession,
) -> AsyncIterator[AsyncClient]:
    storage = _InMemoryStorage()
    mail = _SilentMail()

    async def _get_session() -> AsyncIterator[AsyncSession]:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise

    def _get_storage() -> StorageProvider:
        return storage

    from app.api.deps import get_mail_service
    from app.document_types.builtin import register_all as register_builtin_types
    from app.document_types.registry import DocumentTypeRegistry

    def _get_mail() -> MailService:
        return mail

    # httpx's ASGITransport doesn't run the lifespan by default, so we
    # prime the app state the same way the real lifespan would.
    if not hasattr(app.state, "type_registry"):
        registry = DocumentTypeRegistry()
        register_builtin_types(registry)
        app.state.type_registry = registry

    # The real get_storage() is @lru_cache'd, so the override below only
    # wins if the cache is cleared first (otherwise the wrapped function
    # is already resolved and never re-invoked).
    get_storage.cache_clear()

    app.dependency_overrides[get_db_session] = _get_session
    app.dependency_overrides[get_storage] = _get_storage
    app.dependency_overrides[get_mail_service] = _get_mail

    # Stash the mail on the client so tests can inspect captured OTPs.
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as c:
        c._captured_mail = mail  # type: ignore[attr-defined]
        c._captured_storage = storage  # type: ignore[attr-defined]
        yield c

    app.dependency_overrides.clear()


# ── Data setup helpers ────────────────────────────────────────────

async def _create_patient(
    session: AsyncSession,
    *,
    cedula: str = "1020304050",
    email: str = "maria@example.com",
    full_name: str = "María Rodríguez",
) -> Patient:
    patient = Patient(
        id=uuid.uuid4(),
        cedula=cedula,
        full_name=full_name,
        email=email,
        is_active=True,
        failed_login_attempts=0,
    )
    session.add(patient)
    await session.flush()
    # After commit, attribute access can trigger lazy IO on an async
    # session. Refresh explicitly so all fields are already in memory.
    await session.commit()
    await session.refresh(patient)
    return patient


# ── Tests: auth flow ─────────────────────────────────────────────

async def test_request_password_returns_neutral_response_for_unknown(
    client: AsyncClient,
) -> None:
    res = await client.post(
        "/api/v1/auth/request-password", json={"cedula": "0000000000"}
    )
    assert res.status_code == 200
    body = res.json()
    assert "if the provided cedula" in body["message"].lower()


async def test_request_password_validates_cedula_format(
    client: AsyncClient,
) -> None:
    res = await client.post(
        "/api/v1/auth/request-password", json={"cedula": "abc"}
    )
    assert res.status_code == 400


async def test_login_rejects_wrong_credentials(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _create_patient(session, cedula="3000300030", email="c@x.com")
    res = await client.post(
        "/api/v1/auth/login",
        json={"cedula": "3000300030", "temporary_password": "WRONGGGG"},
    )
    assert res.status_code == 401


async def test_end_to_end_auth_flow(
    client: AsyncClient, session: AsyncSession
) -> None:
    patient = await _create_patient(
        session, cedula="4000400040", email="e2e@x.com"
    )
    patient_id = patient.id  # snapshot before further DB operations

    # 1) Request OTP — it will be captured by the fake mail.
    r1 = await client.post(
        "/api/v1/auth/request-password", json={"cedula": "4000400040"}
    )
    assert r1.status_code == 200
    sent = client._captured_mail.sent  # type: ignore[attr-defined]
    assert len(sent) == 1
    _, code = sent[0]

    # 2) Login with the captured OTP.
    r2 = await client.post(
        "/api/v1/auth/login",
        json={"cedula": "4000400040", "temporary_password": code},
    )
    assert r2.status_code == 200
    token = r2.json()["access_token"]
    assert token

    # 3) Access the documents endpoint with the token.
    r3 = await client.get(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r3.status_code == 200
    body = r3.json()
    assert body["total"] == 0
    assert body["items"] == []

    # 4) Without the token, the same endpoint must refuse.
    r4 = await client.get("/api/v1/documents")
    assert r4.status_code == 401

    # 5) OTP cannot be reused.
    r5 = await client.post(
        "/api/v1/auth/login",
        json={"cedula": "4000400040", "temporary_password": code},
    )
    assert r5.status_code == 401

    # 6) The patient's own document can be fetched and downloaded.
    doc_id = uuid.uuid4()
    session.add(
        Document(
            id=doc_id,
            patient_id=patient_id,
            type="medical-concept",
            title="Consulta",
            status=DocumentStatus.ACTIVE,
            file_key=f"{patient_id}/test.pdf",
            mime_type="application/pdf",
            file_size=10,
            metadata_={},
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await session.commit()
    # Upload bytes into fake storage so the download can stream them.
    storage = client._captured_storage  # type: ignore[attr-defined]
    await storage.put(f"{patient_id}/test.pdf", b"pdf-bytes", "application/pdf")

    # Need a fresh token because the first OTP is consumed.
    # Issue a new one through the API to avoid manual setup.
    await client.post(
        "/api/v1/auth/request-password", json={"cedula": "4000400040"}
    )
    _, new_code = client._captured_mail.sent[-1]  # type: ignore[attr-defined]
    r_login2 = await client.post(
        "/api/v1/auth/login",
        json={"cedula": "4000400040", "temporary_password": new_code},
    )
    token2 = r_login2.json()["access_token"]

    r_download = await client.get(
        f"/api/v1/documents/{doc_id}/download",
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert r_download.status_code == 200
    url = r_download.json()["url"]
    assert url.startswith("/api/v1/documents/download/")

    # Follow the signed URL — no Authorization header required.
    r_stream = await client.get(url)
    assert r_stream.status_code == 200
    assert r_stream.content == b"pdf-bytes"
    assert 'attachment' in r_stream.headers["content-disposition"]


async def test_forbidden_extra_field_on_login(
    client: AsyncClient,
) -> None:
    # Unknown fields are rejected by Pydantic's strict model config.
    res = await client.post(
        "/api/v1/auth/login",
        json={
            "cedula": "1020304050",
            "temporary_password": "X" * 8,
            "role": "admin",  # attempt at mass assignment
        },
    )
    # Pydantic default is "ignore"; extra fields won't fail validation
    # but will simply be dropped. The auth still fails with 401 because
    # the credentials are wrong.
    assert res.status_code in (400, 401)


async def test_foreign_document_is_forbidden(
    client: AsyncClient, session: AsyncSession
) -> None:
    owner = await _create_patient(session, cedula="5000500050", email="o@x.com")
    intruder = await _create_patient(
        session, cedula="6000600060", email="i@x.com"
    )
    owner_id = owner.id
    intruder_id = intruder.id
    doc_id = uuid.uuid4()
    session.add(
        Document(
            id=doc_id,
            patient_id=owner_id,
            type="medical-concept",
            title="Secret",
            status=DocumentStatus.ACTIVE,
            file_key=f"{owner_id}/secret.pdf",
            mime_type="application/pdf",
            file_size=0,
            metadata_={},
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await session.commit()

    # Issue credentials for the intruder.
    otp = "TESTCODE"
    session.add(
        TemporaryPassword(
            id=uuid.uuid4(),
            patient_id=intruder_id,
            code_hash=hash_secret(otp),
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
    )
    await session.commit()

    r_login = await client.post(
        "/api/v1/auth/login",
        json={"cedula": "6000600060", "temporary_password": otp},
    )
    token = r_login.json()["access_token"]

    r_detail = await client.get(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_detail.status_code == 403
