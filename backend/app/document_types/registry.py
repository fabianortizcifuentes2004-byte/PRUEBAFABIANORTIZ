"""Document-type strategy registry.

Adding a new clinical document type means dropping a subclass of
`DocumentTypeStrategy` somewhere, registering it once at startup, and
leaving every other layer untouched — no controller changes, no schema
migrations, no enum updates.

The registry holds each strategy by its immutable `code` so that
metadata validation, filename building and any future per-type hooks
all resolve via a single lookup.
"""
from __future__ import annotations

import abc
from typing import Any


class DocumentTypeStrategy(abc.ABC):
    code: str  # machine-readable id stored in documents.type
    label: str  # human-readable label for UIs

    @abc.abstractmethod
    def validate_metadata(self, metadata: dict[str, Any]) -> None:
        """Raise ValueError if metadata is unsuitable for this type."""

    def build_filename(self, document_id: str) -> str:
        """Filename served to the browser on download.

        The default uses the document code and a short id slice. Types
        with richer domain data (e.g. lab panels) override this.
        """
        return f"{self.code}-{document_id[:8]}.pdf"


class DocumentTypeRegistry:
    def __init__(self) -> None:
        self._strategies: dict[str, DocumentTypeStrategy] = {}

    def register(self, strategy: DocumentTypeStrategy) -> None:
        if strategy.code in self._strategies:
            msg = f"Document type already registered: {strategy.code}"
            raise ValueError(msg)
        self._strategies[strategy.code] = strategy

    def get(self, code: str) -> DocumentTypeStrategy | None:
        return self._strategies.get(code)

    def has(self, code: str) -> bool:
        return code in self._strategies

    def list(self) -> list[DocumentTypeStrategy]:
        return list(self._strategies.values())
