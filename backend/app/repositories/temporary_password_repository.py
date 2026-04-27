"""Repository for one-time-password records."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.temporary_password import TemporaryPassword


class TemporaryPasswordRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save(self, entity: TemporaryPassword) -> TemporaryPassword:
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def find_active_for_patient(
        self, patient_id: uuid.UUID
    ) -> TemporaryPassword | None:
        """Return the most recent still-valid code for the patient, or None.

        Ordered by created_at desc in case any stale non-invalidated codes
        exist; in normal operation `invalidate_all_for_patient` ensures
        at most one active code per patient.
        """
        result = await self.session.execute(
            select(TemporaryPassword)
            .where(
                TemporaryPassword.patient_id == patient_id,
                TemporaryPassword.used_at.is_(None),
                TemporaryPassword.invalidated_at.is_(None),
            )
            .order_by(desc(TemporaryPassword.created_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def invalidate_all_for_patient(self, patient_id: uuid.UUID) -> None:
        """Mark every non-used, non-invalidated code for the patient as invalid.

        Called before issuing a fresh code so that only the newest one
        can ever authenticate.
        """
        now = datetime.now(UTC)
        await self.session.execute(
            update(TemporaryPassword)
            .where(
                TemporaryPassword.patient_id == patient_id,
                TemporaryPassword.used_at.is_(None),
                TemporaryPassword.invalidated_at.is_(None),
            )
            .values(invalidated_at=now)
        )
