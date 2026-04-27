"""Built-in document-type strategies.

These are the three types explicitly called out in the requirements.
Future types should live in sibling modules and be registered in
`register_all(...)` — the rest of the codebase need not change.
"""
from __future__ import annotations

from typing import Any

from app.document_types.registry import DocumentTypeRegistry, DocumentTypeStrategy


class MedicalConceptStrategy(DocumentTypeStrategy):
    code = "medical-concept"
    label = "Concepto médico"

    def validate_metadata(self, metadata: dict[str, Any]) -> None:
        # Permissive by design: clinical notes vary widely. Tighten here
        # once the upstream system of record guarantees specific fields.
        return None

    def build_filename(self, document_id: str) -> str:
        return f"concepto-medico-{document_id[:8]}.pdf"


class ParaclinicalStrategy(DocumentTypeStrategy):
    code = "paraclinical"
    label = "Paraclínicos"

    def validate_metadata(self, metadata: dict[str, Any]) -> None:
        return None

    def build_filename(self, document_id: str) -> str:
        return f"paraclinicos-{document_id[:8]}.pdf"


class ComplementaryExamStrategy(DocumentTypeStrategy):
    code = "complementary-exam"
    label = "Exámenes complementarios"

    def validate_metadata(self, metadata: dict[str, Any]) -> None:
        return None

    def build_filename(self, document_id: str) -> str:
        return f"examen-complementario-{document_id[:8]}.pdf"


def register_all(registry: DocumentTypeRegistry) -> None:
    registry.register(MedicalConceptStrategy())
    registry.register(ParaclinicalStrategy())
    registry.register(ComplementaryExamStrategy())
