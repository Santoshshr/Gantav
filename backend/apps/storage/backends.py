"""Private document storage abstraction supporting local filesystem and Cloudflare R2."""
from __future__ import annotations

import logging
import os
import secrets
import tempfile
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlparse

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings

logger = logging.getLogger(__name__)


class StorageConfigurationError(Exception):
    """Raised when storage configuration is missing or invalid."""


class StorageOperationError(Exception):
    """Raised when a storage operation fails safely without leaking credentials."""


@dataclass(frozen=True)
class StoredObjectMetadata:
    key: str
    size_bytes: int
    content_type: str | None = None


def generate_opaque_object_key(extension: str) -> str:
    """Generate a randomized, non-PII, non-guessable storage key."""
    ext = extension.strip().lower().lstrip(".")
    if ext not in ("pdf", "docx"):
        raise ValueError(f"Unsupported extension for object key: {ext}")
    shard = secrets.token_hex(2)
    return f"docs/{shard}/{uuid.uuid4().hex}.{ext}"


class DocumentStorageBackend(ABC):
    """Unified private storage interface for local development and Cloudflare R2."""

    backend_name: str

    @abstractmethod
    def put_object(self, *, key: str, content: bytes, content_type: str) -> None:
        """Store raw bytes privately under `key`."""

    @abstractmethod
    def open_object(self, *, key: str) -> BinaryIO:
        """Open a stored object for reading (used for local streaming)."""

    @abstractmethod
    def delete_object(self, *, key: str) -> None:
        """Delete an object idempotently (succeeds if already absent)."""

    @abstractmethod
    def object_exists(self, *, key: str) -> bool:
        """Return True if `key` currently exists in storage."""

    @abstractmethod
    def head_object(self, *, key: str) -> StoredObjectMetadata:
        """Return basic object metadata for `key`."""

    @abstractmethod
    def generate_download_url(
        self,
        *,
        key: str,
        filename: str,
        content_type: str,
        expires_in: int | None = None,
    ) -> str | None:
        """Return a short-lived signed GET URL (R2) or None for local streaming."""


class LocalDocumentStorage(DocumentStorageBackend):
    """Private local filesystem storage strictly confined to PRIVATE_MEDIA_ROOT."""

    backend_name = "local"

    def __init__(self, root: Path | str | None = None) -> None:
        raw_root = root if root is not None else settings.PRIVATE_MEDIA_ROOT
        self.root = Path(raw_root).resolve()

    def _resolve_safe_path(self, key: str) -> Path:
        if not key or key.startswith("/") or ".." in Path(key).parts:
            raise StorageOperationError("Invalid storage key.")
        target = (self.root / key).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise StorageOperationError("Storage key escapes private storage root.") from exc
        return target

    def put_object(self, *, key: str, content: bytes, content_type: str) -> None:
        target = self._resolve_safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=target.parent, prefix=".tmp_")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            os.replace(tmp_path, target)
        except OSError as exc:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            logger.error("Local storage write failed for key prefix %s", key[:12])
            raise StorageOperationError("Failed to store document locally.") from exc

    def open_object(self, *, key: str) -> BinaryIO:
        target = self._resolve_safe_path(key)
        if not target.is_file():
            raise StorageOperationError("Stored document not found.")
        return target.open("rb")

    def delete_object(self, *, key: str) -> None:
        target = self._resolve_safe_path(key)
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            logger.error("Local storage delete failed for key prefix %s", key[:12])
            raise StorageOperationError("Failed to delete local document.") from exc

    def object_exists(self, *, key: str) -> bool:
        target = self._resolve_safe_path(key)
        return target.is_file()

    def head_object(self, *, key: str) -> StoredObjectMetadata:
        target = self._resolve_safe_path(key)
        if not target.is_file():
            raise StorageOperationError("Stored document not found.")
        return StoredObjectMetadata(key=key, size_bytes=target.stat().st_size)

    def generate_download_url(
        self,
        *,
        key: str,
        filename: str,
        content_type: str,
        expires_in: int | None = None,
    ) -> str | None:
        return None


class R2DocumentStorage(DocumentStorageBackend):
    """Cloudflare R2 private S3-compatible storage backend using boto3."""

    backend_name = "r2"

    def __init__(self) -> None:
        account_id = getattr(settings, "R2_ACCOUNT_ID", "")
        endpoint_url = getattr(settings, "R2_ENDPOINT_URL", "")
        access_key_id = getattr(settings, "R2_ACCESS_KEY_ID", "")
        secret_access_key = getattr(settings, "R2_SECRET_ACCESS_KEY", "")
        bucket_name = getattr(settings, "R2_BUCKET_NAME", "")
        ttl = int(getattr(settings, "R2_PRESIGNED_URL_TTL_SECONDS", 300))

        if not endpoint_url and account_id:
            endpoint_url = f"https://{account_id}.r2.cloudflarestorage.com"

        missing = [
            name
            for name, value in (
                ("R2_ENDPOINT_URL (or R2_ACCOUNT_ID)", endpoint_url),
                ("R2_ACCESS_KEY_ID", access_key_id),
                ("R2_SECRET_ACCESS_KEY", secret_access_key),
                ("R2_BUCKET_NAME", bucket_name),
            )
            if not value
        ]
        if missing:
            raise StorageConfigurationError(
                f"Incomplete Cloudflare R2 configuration. Missing: {', '.join(missing)}."
            )

        parsed = urlparse(endpoint_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise StorageConfigurationError("R2_ENDPOINT_URL must be a valid HTTPS URL.")
        if ttl <= 0 or ttl > 900:
            raise StorageConfigurationError("R2_PRESIGNED_URL_TTL_SECONDS must be between 1 and 900 seconds.")

        self.bucket_name = bucket_name
        self.default_ttl = ttl
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name="auto",
            config=Config(
                signature_version="s3v4",
                connect_timeout=5,
                read_timeout=15,
                retries={"max_attempts": 2, "mode": "standard"},
            ),
        )

    def put_object(self, *, key: str, content: bytes, content_type: str) -> None:
        try:
            self._client.put_object(
                Bucket=self.bucket_name,
                Key=key,
                Body=content,
                ContentType=content_type,
            )
        except (BotoCoreError, ClientError) as exc:
            logger.error("R2 put_object failed (%s)", exc.__class__.__name__)
            raise StorageOperationError("Failed to upload document to private storage.") from exc

    def open_object(self, *, key: str) -> BinaryIO:
        try:
            response = self._client.get_object(Bucket=self.bucket_name, Key=key)
            return response["Body"]
        except (BotoCoreError, ClientError) as exc:
            logger.error("R2 get_object failed (%s)", exc.__class__.__name__)
            raise StorageOperationError("Failed to retrieve document from private storage.") from exc

    def delete_object(self, *, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self.bucket_name, Key=key)
        except (BotoCoreError, ClientError) as exc:
            logger.error("R2 delete_object failed (%s)", exc.__class__.__name__)
            raise StorageOperationError("Failed to delete document from private storage.") from exc

    def object_exists(self, *, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self.bucket_name, Key=key)
            return True
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in ("404", "NoSuchKey", "NotFound"):
                return False
            logger.error("R2 head_object check failed (%s)", code)
            raise StorageOperationError("Failed to verify object existence in private storage.") from exc
        except BotoCoreError as exc:
            logger.error("R2 head_object transport error (%s)", exc.__class__.__name__)
            raise StorageOperationError("Failed to verify object existence in private storage.") from exc

    def head_object(self, *, key: str) -> StoredObjectMetadata:
        try:
            res = self._client.head_object(Bucket=self.bucket_name, Key=key)
            return StoredObjectMetadata(
                key=key,
                size_bytes=int(res.get("ContentLength", 0)),
                content_type=res.get("ContentType"),
            )
        except (BotoCoreError, ClientError) as exc:
            logger.error("R2 head_object failed (%s)", exc.__class__.__name__)
            raise StorageOperationError("Failed to retrieve document metadata.") from exc

    def generate_download_url(
        self,
        *,
        key: str,
        filename: str,
        content_type: str,
        expires_in: int | None = None,
    ) -> str:
        ttl = expires_in if expires_in is not None else self.default_ttl
        safe_ascii = filename.replace('"', "").replace("\\", "").replace("\r", "").replace("\n", "")
        try:
            return self._client.generate_presigned_url(
                ClientMethod="get_object",
                Params={
                    "Bucket": self.bucket_name,
                    "Key": key,
                    "ResponseContentType": content_type,
                    "ResponseContentDisposition": f'attachment; filename="{safe_ascii}"',
                },
                ExpiresIn=ttl,
            )
        except (BotoCoreError, ClientError) as exc:
            logger.error("R2 presigned URL generation failed (%s)", exc.__class__.__name__)
            raise StorageOperationError("Failed to generate secure download link.") from exc


def get_document_storage(backend_override: str | None = None) -> DocumentStorageBackend:
    """Instantiate the configured private document storage backend."""
    backend = (backend_override or getattr(settings, "STORAGE_BACKEND", "local")).strip().lower()
    if backend == "local":
        return LocalDocumentStorage()
    if backend == "r2":
        return R2DocumentStorage()
    raise StorageConfigurationError(f"Unsupported STORAGE_BACKEND: '{backend}'. Expected 'local' or 'r2'.")

