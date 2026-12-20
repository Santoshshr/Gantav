"""Malware-scanning abstraction with fail-closed default behavior."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from django.conf import settings


@dataclass(frozen=True)
class ScanResult:
    status: str  # Matches ScanStatus values: PENDING | CLEAN | INFECTED | ERROR
    detail: str = ""


class DocumentScanner(ABC):
    """Abstract malware-scanner interface decoupled from storage backends."""

    @abstractmethod
    def scan(self, *, storage_key: str, content: bytes, mime_type: str) -> ScanResult:
        """Evaluate uploaded content and return a ScanResult."""


class FailClosedDocumentScanner(DocumentScanner):
    """Default scanner when no operational malware-scanning provider is configured.

    Always returns PENDING so newly uploaded documents stay QUARANTINED and
    cannot be activated or downloaded until a real scanner marks them CLEAN.
    """

    def scan(self, *, storage_key: str, content: bytes, mime_type: str) -> ScanResult:
        return ScanResult(
            status="PENDING",
            detail="No operational malware scanner is configured; document remains quarantined.",
        )


def get_document_scanner() -> DocumentScanner:
    """Return the configured document scanner (fails closed by default)."""
    backend = getattr(settings, "DOCUMENT_SCANNER_BACKEND", "fail_closed").strip().lower()
    if backend == "fail_closed":
        return FailClosedDocumentScanner()
    # Unknown scanner backend fails closed rather than silently marking CLEAN.
    return FailClosedDocumentScanner()

