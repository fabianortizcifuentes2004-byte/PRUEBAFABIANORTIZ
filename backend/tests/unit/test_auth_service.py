"""Unit tests for AuthService.

Uses in-memory fakes for the repositories and mail gateway so the
security-critical rules (neutral responses, single-use, lockout) can
be exercised without touching Postgres or SMTP.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.core.config import Settings
from app.core.security import hash_secret
from app.domain.patient import Patient
from app.domain.temporary_password import TemporaryPassword
from app.services.auth_service import AuthService


# ── Fakes ────────────────────────────────────────────────────────

class _FakePatientRepo:
    def __init__(self) -> None:
        self.by_cedula: dict[str, Patient] = {}
        self.by_id: dict[uuid.UUID, Patient] = {}
        self.saved: list[Patient] = []

    def add(self, patient: Patient) -> None:
        self.by_cedula[patient.cedula] = patient
        self.by_id[patient.id] = patient

    async def find_by_cedula(self, cedula: str) -> Patient | None:
        return self.by_cedula.get(cedula)

    async def find_by_id(self, pid: uuid.UUID) -> Patient | None:
        return self.by_id.get(pid)

    async def save(self, patient: Patient) -> Patient:
        self.saved.append(patient)
        self.by_cedula[patient.cedula] = patient
        self.by_id[patient.id] = patient
        return patient


class _FakeTempPasswordRepo:
    def __init__(self) -> None:
        self.active_by_patient: dict[uuid.UUID, TemporaryPassword] = {}
        self.invalidations: list[uuid.UUID] = []
        self.saved: list[TemporaryPassword] = []

    async def save(self, entity: TemporaryPassword) -> TemporaryPassword:
        self.saved.append(entity)
        self.active_by_patient[entity.patient_id] = entity
        return entity

    async def find_active_for_patient(
        self, pid: uuid.UUID
    ) -> TemporaryPassword | None:
        entity = self.active_by_patient.get(pid)
        return entity if entity is not None and entity.is_valid() else None

    async def invalidate_all_for_patient(self, pid: uuid.UUID) -> None:
        self.invalidations.append(pid)
        entity = self.active_by_patient.pop(pid, None)
        if entity is not None:
            entity.invalidate()


class _FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str, int]] = []

    async def send_temporary_password(
        self, to: str, full_name: str, code: str, expires_in_minutes: int
    ) -> None:
        self.sent.append((to, full_name, code, expires_in_minutes))


# ── Helpers ──────────────────────────────────────────────────────

def _build_settings() -> Settings:
    return Settings(
        jwt_secret=SecretStr("x" * 40),
        otp_length=8,
        otp_expires_minutes=15,
        max_login_attempts=5,
        login_lockout_minutes=15,
        mail_from_address="x@x.com",
    )


def _build_patient() -> Patient:
    return Patient(
        id=uuid.uuid4(),
        cedula="1020304050",
        full_name="María Rodríguez",
        email="maria@example.com",
        password_hash=None,
        is_active=True,
        failed_login_attempts=0,
        locked_until=None,
    )


def _build_service(
    patient: Patient | None = None,
) -> tuple[AuthService, _FakePatientRepo, _FakeTempPasswordRepo, _FakeMail]:
    patients = _FakePatientRepo()
    if patient is not None:
        patients.add(patient)
    temp_passwords = _FakeTempPasswordRepo()
    mail = _FakeMail()
    service = AuthService(patients, temp_passwords, mail, _build_settings())  # type: ignore[arg-type]
    return service, patients, temp_passwords, mail


# ── Request OTP tests ────────────────────────────────────────────

async def test_request_password_neutral_for_unknown_cedula() -> None:
    service, _, temps, mail = _build_service()
    res = await service.request_password("0000000000")
    assert "if the provided cedula" in res.message.lower()
    assert res.expires_in_minutes == 15
    assert mail.sent == []
    assert temps.saved == []


async def test_request_password_neutral_for_inactive_patient() -> None:
    patient = _build_patient()
    patient.is_active = False
    service, _, _, mail = _build_service(patient)
    res = await service.request_password(patient.cedula)
    assert "if the provided cedula" in res.message.lower()
    assert mail.sent == []


async def test_request_password_issues_new_code_and_invalidates_previous() -> None:
    patient = _build_patient()
    service, _, temps, mail = _build_service(patient)

    await service.request_password(patient.cedula, request_ip="127.0.0.1")

    assert patient.id in temps.invalidations
    assert len(temps.saved) == 1
    assert len(mail.sent) == 1
    to, name, code, exp_min = mail.sent[0]
    assert to == patient.email
    assert name == patient.full_name
    assert len(code) == 8
    assert exp_min == 15


async def test_request_password_skips_when_locked() -> None:
    patient = _build_patient()
    patient.locked_until = datetime.now(UTC) + timedelta(minutes=5)
    service, _, temps, mail = _build_service(patient)

    await service.request_password(patient.cedula)

    assert mail.sent == []
    assert temps.saved == []


# ── Login tests ──────────────────────────────────────────────────

async def _seed_otp(
    temps: _FakeTempPasswordRepo,
    patient: Patient,
    plaintext: str,
    *,
    expires_in: timedelta = timedelta(minutes=10),
    used_at: datetime | None = None,
) -> TemporaryPassword:
    entity = TemporaryPassword(
        id=uuid.uuid4(),
        patient_id=patient.id,
        code_hash=hash_secret(plaintext),
        expires_at=datetime.now(UTC) + expires_in,
        used_at=used_at,
        invalidated_at=None,
    )
    await temps.save(entity)
    return entity


async def test_login_rejects_unknown_cedula() -> None:
    service, _, _, _ = _build_service()
    with pytest.raises(HTTPException) as exc:
        await service.login("0000000000", "whatever")
    assert exc.value.status_code == 401


async def test_login_rejects_locked_account() -> None:
    patient = _build_patient()
    patient.locked_until = datetime.now(UTC) + timedelta(minutes=5)
    service, _, _, _ = _build_service(patient)
    with pytest.raises(HTTPException) as exc:
        await service.login(patient.cedula, "A9F3B7X2")
    assert exc.value.status_code == 401


async def test_login_increments_failed_attempts_on_wrong_code() -> None:
    patient = _build_patient()
    service, patients, _, _ = _build_service(patient)

    with pytest.raises(HTTPException):
        await service.login(patient.cedula, "WRONG")

    assert patient.failed_login_attempts == 1
    assert patient in patients.saved


async def test_login_locks_after_max_attempts() -> None:
    patient = _build_patient()
    patient.failed_login_attempts = 4  # one away from the limit (5)
    service, _, _, _ = _build_service(patient)

    with pytest.raises(HTTPException):
        await service.login(patient.cedula, "WRONG")

    assert patient.failed_login_attempts == 5
    assert patient.locked_until is not None


async def test_login_issues_jwt_and_marks_otp_used() -> None:
    patient = _build_patient()
    service, _, temps, _ = _build_service(patient)
    otp = await _seed_otp(temps, patient, "A9F3B7X2")

    res = await service.login(patient.cedula, "A9F3B7X2")

    assert res.access_token
    assert res.token_type == "Bearer"
    assert res.patient.id == str(patient.id)
    # Email in response must be masked, not the raw value.
    assert res.patient.email != patient.email
    assert "@example.com" in res.patient.email
    assert otp.used_at is not None


async def test_login_rejects_expired_otp_even_if_hash_matches() -> None:
    patient = _build_patient()
    service, _, temps, _ = _build_service(patient)
    await _seed_otp(
        temps, patient, "A9F3B7X2", expires_in=timedelta(seconds=-1)
    )
    with pytest.raises(HTTPException):
        await service.login(patient.cedula, "A9F3B7X2")


async def test_login_rejects_previously_used_otp() -> None:
    patient = _build_patient()
    service, _, temps, _ = _build_service(patient)
    await _seed_otp(
        temps, patient, "A9F3B7X2", used_at=datetime.now(UTC)
    )
    with pytest.raises(HTTPException):
        await service.login(patient.cedula, "A9F3B7X2")
