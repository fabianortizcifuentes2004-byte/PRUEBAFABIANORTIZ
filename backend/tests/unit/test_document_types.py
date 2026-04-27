"""Unit tests for the document-type strategy registry."""
from __future__ import annotations

from typing import Any

import pytest

from app.document_types.builtin import register_all
from app.document_types.registry import DocumentTypeRegistry, DocumentTypeStrategy


class _DummyStrategy(DocumentTypeStrategy):
    def __init__(self, code: str) -> None:
        self.code = code
        self.label = code

    def validate_metadata(self, metadata: dict[str, Any]) -> None:
        return None


def test_register_and_retrieve() -> None:
    reg = DocumentTypeRegistry()
    s = _DummyStrategy("medical-concept")
    reg.register(s)
    assert reg.has("medical-concept")
    assert reg.get("medical-concept") is s


def test_duplicate_registration_raises() -> None:
    reg = DocumentTypeRegistry()
    reg.register(_DummyStrategy("x"))
    with pytest.raises(ValueError, match="already registered"):
        reg.register(_DummyStrategy("x"))


def test_unknown_code_returns_none() -> None:
    reg = DocumentTypeRegistry()
    assert reg.get("unknown") is None
    assert reg.has("unknown") is False


def test_builtin_strategies_register_all_three_types() -> None:
    reg = DocumentTypeRegistry()
    register_all(reg)
    codes = {s.code for s in reg.list()}
    assert codes == {"medical-concept", "paraclinical", "complementary-exam"}


def test_builtin_filenames_follow_type_convention() -> None:
    reg = DocumentTypeRegistry()
    register_all(reg)
    mc = reg.get("medical-concept")
    assert mc is not None
    assert mc.build_filename("11111111-1111-4111-8111-111111111111").startswith(
        "concepto-medico-"
    )
