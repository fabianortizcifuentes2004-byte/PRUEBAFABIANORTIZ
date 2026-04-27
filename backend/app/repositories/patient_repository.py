"""Patient repository.

Keeping a dedicated class (rather than sprinkling SQLAlchemy queries
throughout the service layer) gives us a single seam for caching,
logging, or swapping to a different persistence layer later.
"""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.patient import Patient


class PatientRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def find_by_id(self, patient_id: uuid.UUID) -> Patient | None:
        return await self.session.get(Patient, patient_id)

    async def find_by_cedula(self, cedula: str) -> Patient | None:
        result = await self.session.execute(
            select(Patient).where(Patient.cedula == cedula)
        )
        return result.scalar_one_or_none()

    async def save(self, patient: Patient) -> Patient:
        self.session.add(patient)
        await self.session.flush()
        return patient
