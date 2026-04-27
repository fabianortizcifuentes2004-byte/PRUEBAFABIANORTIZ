"""Seed script: inserts demo patients and documents for local testing.

Idempotent — truncates the relevant tables first so running it several
times leaves the database in the same state.

Usage:
    python -m scripts.seed
"""
from __future__ import annotations

import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

# Allow running both as `python -m scripts.seed` and as a plain script.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings  # noqa: E402
from app.db.session import build_sync_engine  # noqa: E402
from app.domain.document import Document, DocumentStatus  # noqa: E402
from app.domain.patient import Patient  # noqa: E402
from scripts.pdf_writer import write_demo_pdf  # noqa: E402

logging.basicConfig(level="INFO", format="%(levelname)s %(message)s")
log = logging.getLogger("seed")


PATIENTS_DATA = [
    {
        "cedula": "1020304050",
        "full_name": "María Elena Rodríguez",
        "email": "maria.rodriguez@example.com",
    },
    {
        "cedula": "1122334455",
        "full_name": "Carlos Andrés Martínez",
        "email": "carlos.martinez@example.com",
    },
    {
        "cedula": "9988776655",
        "full_name": "Ana Sofía Hernández",
        "email": "ana.hernandez@example.com",
    },
]


DOC_TEMPLATES = [
    {
        "type": "medical-concept",
        "title": "Consulta de medicina general",
        "metadata": {
            "physician": "Dra. María Rodríguez",
            "speciality": "Medicina General",
            "diagnosis": "J00 - Resfriado común",
            "notes": "Reposo y líquidos abundantes.",
        },
        "lines": [
            "Institución: Clinical Docs Health Network",
            "Fecha: 2026-03-14",
            "Paciente: %PATIENT%",
            "",
            "Motivo de consulta: malestar general de 3 días.",
            "Diagnóstico: J00 - Resfriado común.",
            "Indicaciones: reposo, hidratación, acetaminofén 500 mg c/8h.",
        ],
    },
    {
        "type": "paraclinical",
        "title": "Hemograma completo",
        "metadata": {
            "laboratory": "Lab Central",
            "panel": "Hemograma + PCR",
            "values": {
                "hemoglobina": "14.2 g/dL",
                "leucocitos": "7.800 /uL",
                "plaquetas": "240.000 /uL",
            },
        },
        "lines": [
            "Institución: Laboratorio Central",
            "Fecha: 2026-03-16",
            "Paciente: %PATIENT%",
            "",
            "Hemoglobina: 14.2 g/dL  (rango 13.5 - 17.5)",
            "Leucocitos: 7.800 /uL   (rango 4.500 - 11.000)",
            "Plaquetas: 240.000 /uL  (rango 150.000 - 450.000)",
            "PCR: 2.1 mg/L           (normal < 5)",
        ],
    },
    {
        "type": "complementary-exam",
        "title": "Radiografía de tórax PA",
        "metadata": {
            "modality": "Radiología",
            "body_part": "Tórax",
            "radiologist": "Dr. Jorge Pineda",
            "findings": "Sin hallazgos patológicos.",
        },
        "lines": [
            "Institución: Centro de Imágenes Diagnósticas",
            "Fecha: 2026-03-20",
            "Paciente: %PATIENT%",
            "",
            "Estudio: Rx de tórax proyección PA.",
            "Hallazgos: campos pulmonares sin consolidaciones.",
            "Silueta cardiaca de tamaño y forma normales.",
            "Impresión diagnóstica: estudio dentro de límites normales.",
        ],
    },
]


def run() -> None:
    settings = get_settings()
    engine = build_sync_engine(settings)
    storage_root = settings.storage_local_path_resolved

    with Session(engine) as session, session.begin():
        log.info("wiping tables")
        session.execute(
            text(
                "TRUNCATE document_access_logs, documents, "
                "temporary_passwords, patients RESTART IDENTITY CASCADE"
            )
        )

        saved_patients: list[Patient] = []
        for data in PATIENTS_DATA:
            patient = Patient(
                id=uuid4(),
                cedula=data["cedula"],
                full_name=data["full_name"],
                email=data["email"],
                is_active=True,
                failed_login_attempts=0,
                locked_until=None,
            )
            session.add(patient)
            saved_patients.append(patient)
            log.info("patient %s — %s", data["cedula"], data["full_name"])

        session.flush()  # so patient.id is available

        for patient in saved_patients:
            for tpl in DOC_TEMPLATES:
                doc_id = uuid4()
                file_key = (
                    f"{patient.id}/{tpl['type']}-"
                    f"{int(time.time()*1000)}-{doc_id.hex[:6]}.pdf"
                )
                abs_path = storage_root / file_key
                lines = [
                    line.replace("%PATIENT%", patient.full_name)
                    for line in tpl["lines"]
                ]
                write_demo_pdf(
                    abs_path,
                    f"{tpl['title']} - {patient.full_name.split()[0]}",
                    lines,
                )
                size = abs_path.stat().st_size
                doc = Document(
                    id=doc_id,
                    patient_id=patient.id,
                    type=tpl["type"],
                    title=f"{tpl['title']} - {patient.full_name.split()[0]}",
                    status=DocumentStatus.ACTIVE,
                    file_key=file_key,
                    mime_type="application/pdf",
                    file_size=size,
                    metadata_=tpl["metadata"],
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
                session.add(doc)
                log.info("  • %s -> %s (%d B)", tpl["type"], file_key, size)

    log.info("")
    log.info("seed complete")
    log.info("demo credentials (request OTP via POST /auth/request-password):")
    for p in PATIENTS_DATA:
        log.info("  cedula=%s  email=%s", p["cedula"], p["email"])


if __name__ == "__main__":
    run()
