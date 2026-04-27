"""Authentication application service.

Responsibilities:
  * Issue single-use OTPs and deliver them via email.
  * Verify OTPs, enforcing expiration, single-use and lockout rules.
  * Produce signed JWTs carrying the patient identity.

Security considerations embedded in this class:

1. Response neutrality. `request_password` returns the same message
   whether the cedula exists or not, to prevent user enumeration.
2. Credential hashing. The OTP is never stored in plaintext.
3. Lockout. After N failed attempts the account is temporarily frozen.
4. OTP invalidation. Issuing a new code invalidates any previous code.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    generate_otp,
    hash_secret,
    mask_email,
    verify_secret,
)
from app.domain.patient import Patient
from app.domain.temporary_password import TemporaryPassword
from app.infrastructure.mail.mail_service import MailService
from app.repositories.patient_repository import PatientRepository
from app.repositories.temporary_password_repository import TemporaryPasswordRepository
from app.schemas.auth import (
    AuthenticatedPatientPublic,
    LoginResponse,
    RequestPasswordResponse,
)

logger = logging.getLogger(__name__)

_NEUTRAL_REQUEST_MESSAGE = (
    "If the provided cedula belongs to a registered patient, a temporary "
    "password has been sent to the registered email."
)


class AuthService:
    def __init__(
        self,
        patients: PatientRepository,
        temp_passwords: TemporaryPasswordRepository,
        mail: MailService,
        settings: Settings,
    ) -> None:
        self.patients = patients
        self.temp_passwords = temp_passwords
        self.mail = mail
        self.settings = settings

    # ── Request OTP ────────────────────────────────────────────────

    async def request_password(
        self, cedula: str, request_ip: str | None = None
    ) -> RequestPasswordResponse:
        neutral = RequestPasswordResponse(
            message=_NEUTRAL_REQUEST_MESSAGE,
            expires_in_minutes=self.settings.otp_expires_minutes,
        )

        patient = await self.patients.find_by_cedula(cedula)
        if patient is None or not patient.is_active:
            logger.info("auth.otp.unknown_or_inactive")
            return neutral

        if patient.is_locked():
            logger.warning("auth.otp.locked patient_id=%s", patient.id)
            return neutral

        # Invalidate any previous unused codes *before* creating a new one,
        # so only the latest is ever valid.
        await self.temp_passwords.invalidate_all_for_patient(patient.id)

        plaintext = generate_otp(self.settings.otp_length)
        expires_at = datetime.now(UTC) + timedelta(
            minutes=self.settings.otp_expires_minutes
        )
        entity = TemporaryPassword(
            patient_id=patient.id,
            code_hash=hash_secret(plaintext),
            expires_at=expires_at,
            request_ip=request_ip,
        )
        await self.temp_passwords.save(entity)

        await self.mail.send_temporary_password(
            to=patient.email,
            full_name=patient.full_name,
            code=plaintext,
            expires_in_minutes=self.settings.otp_expires_minutes,
        )

        logger.info("auth.otp.issued patient_id=%s", patient.id)
        return neutral

    # ── Login ─────────────────────────────────────────────────────

    async def login(self, cedula: str, temporary_password: str) -> LoginResponse:
        patient = await self.patients.find_by_cedula(cedula)
        if patient is None or not patient.is_active:
            # Same generic error for missing and inactive patients.
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
            )

        if patient.is_locked():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=(
                    "Account temporarily locked due to repeated failed "
                    "attempts. Try again later."
                ),
            )

        active = await self.temp_passwords.find_active_for_patient(patient.id)
        is_match = (
            active is not None
            and active.is_valid()
            and verify_secret(temporary_password, active.code_hash)
        )

        if not is_match:
            await self._record_failed_attempt(patient)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
            )

        # Success: consume OTP, reset counters, issue JWT.
        assert active is not None  # narrowed by is_match above
        active.mark_used()
        patient.reset_login_attempts()
        await self.temp_passwords.save(active)
        await self.patients.save(patient)

        token, expires_in = create_access_token(
            subject=str(patient.id),
            secret=self.settings.jwt_secret.get_secret_value(),
            extra_claims={"cedula": patient.cedula},
            expires_minutes=self.settings.jwt_expires_minutes,
            algorithm=self.settings.jwt_algorithm,
        )

        logger.info("auth.login.success patient_id=%s", patient.id)
        return LoginResponse(
            access_token=token,
            token_type="Bearer",
            expires_in=expires_in,
            patient=AuthenticatedPatientPublic(
                id=str(patient.id),
                cedula=patient.cedula,
                full_name=patient.full_name,
                email=mask_email(patient.email),
            ),
        )

    async def _record_failed_attempt(self, patient: Patient) -> None:
        patient.register_failed_attempt(
            self.settings.max_login_attempts,
            self.settings.login_lockout_minutes,
        )
        await self.patients.save(patient)
        logger.warning(
            "auth.login.failed patient_id=%s attempts=%d",
            patient.id,
            patient.failed_login_attempts,
        )

    # ── Used by the JWT dependency ────────────────────────────────

    async def get_active_patient(self, patient_id: UUID) -> Patient:
        """Look up the patient behind a JWT, enforcing active status.

        Re-reading on every request means an admin who flips `is_active`
        sees the effect immediately, without needing a token denylist.
        """
        patient = await self.patients.find_by_id(patient_id)
        if patient is None or not patient.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired session",
            )
        return patient
