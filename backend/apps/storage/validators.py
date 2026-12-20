"""Strict server-side validation for uploaded candidate CVs (PDF and DOCX only)."""
from __future__ import annotations

import hashlib
import io
import os
import re
import zipfile
from dataclasses import dataclass

from django.core.files.uploadedfile import UploadedFile

MAX_CV_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_DOCX_ENTRIES = 500
MAX_DOCX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_DOCX_SINGLE_ENTRY_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_DOCX_COMPRESSION_RATIO = 100

ALLOWED_EXTENSIONS = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

ALLOWED_DECLARED_MIMES = {
    "pdf": {"application/pdf"},
    "docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    },
}

REQUIRED_DOCX_ENTRIES = {"[Content_Types].xml", "word/document.xml"}
DANGEROUS_SIGNATURES = (b"MZ", b"\x7fELF", b"#!", b"<html", b"<!doctype", b"<script", b"<svg")


class DocumentValidationError(Exception):
    """Raised when an uploaded CV fails server-side security or format validation."""


@dataclass(frozen=True)
class ValidatedCV:
    original_filename: str
    extension: str
    mime_type: str
    size_bytes: int
    sha256_checksum: str
    content: bytes


def sanitize_filename(raw_name: str, fallback_ext: str) -> str:
    """Strip directory components and unsafe header/control characters for display metadata."""
    base = os.path.basename((raw_name or "").replace("\\", "/")).strip()
    base = re.sub(r"[\x00-\x1f\x7f\"';]", "", base)
    base = re.sub(r"\s+", " ", base).strip()
    if not base or base in (".", ".."):
        return f"cv.{fallback_ext}"
    stem, _ext = os.path.splitext(base)
    safe_stem = re.sub(r"[^A-Za-z0-9._\- ()]", "_", stem).strip(" ._") or "cv"
    safe_stem = safe_stem[:160]
    return f"{safe_stem}.{fallback_ext}"


def _read_bounded_bytes(uploaded_file: UploadedFile) -> bytes:
    """Read uploaded file in chunks up to MAX_CV_SIZE_BYTES + 1 to prevent memory exhaustion."""
    chunks: list[bytes] = []
    total = 0
    for chunk in uploaded_file.chunks(chunk_size=64 * 1024):
        total += len(chunk)
        if total > MAX_CV_SIZE_BYTES:
            raise DocumentValidationError("File exceeds the maximum allowed size of 5 MB.")
        chunks.append(chunk)
    data = b"".join(chunks)
    if len(data) == 0:
        raise DocumentValidationError("Uploaded file is empty.")
    return data


def _validate_pdf_bytes(data: bytes) -> None:
    stripped_head = data[:16].lstrip()
    if any(stripped_head.lower().startswith(sig.lower()) for sig in DANGEROUS_SIGNATURES):
        raise DocumentValidationError("File content is not a valid PDF document.")
    if not data.startswith(b"%PDF-"):
        raise DocumentValidationError("Invalid PDF file signature.")
    if b"%%EOF" not in data[-2048:]:
        raise DocumentValidationError("Malformed PDF document (missing EOF marker).")


def _validate_docx_bytes(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise DocumentValidationError("Invalid DOCX archive signature.")

    try:
        archive = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise DocumentValidationError("Corrupted or invalid DOCX archive.") from exc

    with archive:
        infos = archive.infolist()
        if len(infos) == 0:
            raise DocumentValidationError("DOCX archive is empty.")
        if len(infos) > MAX_DOCX_ENTRIES:
            raise DocumentValidationError("DOCX archive exceeds maximum allowed entry count.")

        names: set[str] = set()
        total_uncompressed = 0

        for info in infos:
            name = info.filename
            names.add(name)

            # Path traversal guard
            if name.startswith("/") or name.startswith("\\") or "\\" in name or ".." in name.split("/"):
                raise DocumentValidationError("DOCX archive contains unsafe file paths.")

            lower_name = name.lower()
            # Reject macros, VBA projects, embedded executables, and ActiveX binaries
            if (
                "vbaproject.bin" in lower_name
                or lower_name.endswith(".bin")
                or lower_name.endswith(".exe")
                or lower_name.endswith(".dll")
                or lower_name.endswith(".js")
                or lower_name.endswith(".vbs")
                or "activex" in lower_name
            ):
                raise DocumentValidationError("Macro-enabled or active-content DOCX files are not permitted.")

            if info.file_size > MAX_DOCX_SINGLE_ENTRY_BYTES:
                raise DocumentValidationError("DOCX archive contains an oversized entry.")

            total_uncompressed += info.file_size
            if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise DocumentValidationError("DOCX archive exceeds maximum allowed decompressed size.")

            if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_DOCX_COMPRESSION_RATIO:
                raise DocumentValidationError("Suspicious DOCX compression ratio detected.")

        missing_required = REQUIRED_DOCX_ENTRIES - names
        if missing_required:
            raise DocumentValidationError("Invalid DOCX structure (missing required document entries).")

        # Verify CRC integrity of required XML entries
        for required_name in REQUIRED_DOCX_ENTRIES:
            try:
                content = archive.read(required_name)
                if not content.strip():
                    raise DocumentValidationError("DOCX contains empty required XML entries.")
            except (zipfile.BadZipFile, RuntimeError) as exc:
                raise DocumentValidationError("Corrupted DOCX content.") from exc


def validate_uploaded_cv(uploaded_file: UploadedFile) -> ValidatedCV:
    """Validate an uploaded CV file strictly on the backend and compute its SHA-256 checksum."""
    if uploaded_file is None:
        raise DocumentValidationError("A file is required.")

    raw_name = getattr(uploaded_file, "name", "") or ""
    if ".." in raw_name.replace("\\", "/").split("/"):
        raise DocumentValidationError("Filename contains invalid path traversal sequences.")

    _, raw_ext = os.path.splitext(raw_name)
    ext = raw_ext.lower().lstrip(".")
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentValidationError("Unsupported file format. Only PDF and DOCX files are allowed.")

    declared_mime = (getattr(uploaded_file, "content_type", "") or "").split(";")[0].strip().lower()
    if declared_mime and declared_mime not in ALLOWED_DECLARED_MIMES[ext]:
        raise DocumentValidationError("Uploaded file MIME type does not match its file extension.")

    declared_size = getattr(uploaded_file, "size", None)
    if declared_size is not None and declared_size > MAX_CV_SIZE_BYTES:
        raise DocumentValidationError("File exceeds the maximum allowed size of 5 MB.")

    data = _read_bounded_bytes(uploaded_file)

    if ext == "pdf":
        _validate_pdf_bytes(data)
    elif ext == "docx":
        _validate_docx_bytes(data)

    checksum = hashlib.sha256(data).hexdigest()
    safe_name = sanitize_filename(raw_name, ext)

    return ValidatedCV(
        original_filename=safe_name,
        extension=ext,
        mime_type=ALLOWED_EXTENSIONS[ext],
        size_bytes=len(data),
        sha256_checksum=checksum,
        content=data,
    )

