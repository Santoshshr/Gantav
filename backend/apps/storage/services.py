"""Business logic services for private CV upload, scanning, download, and reliable deletion."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import BinaryIO
from uuid import UUID

from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.candidates.models import JobSeekerProfile
from apps.storage.backends import (
    DocumentStorageBackend,
    StorageConfigurationError,
    StorageOperationError,
    generate_opaque_object_key,
    get_document_storage,
)
from apps.storage.models import (
    CandidateDocument,
    DocumentCategory,
    DocumentStatus,
    ScanStatus,
)
from apps.storage.scanners import DocumentScanner, get_document_scanner
from apps.storage.validators import validate_uploaded_cv

logger = logging.getLogger(__name__)

MAX_ACTIVE_CVS_PER_CANDIDATE = 3
MAX_PENDING_REPLACEMENT_CVS = 1


class DocumentQuotaExceededError(Exception):
    """Raised when a candidate exceeds the maximum active CV quota."""


class DocumentAccessError(Exception):
    """Raised when a document cannot be accessed, downloaded, or modified."""


class DocumentNotFoundError(Exception):
    """Raised when a requested document does not exist for the owning candidate."""


@dataclass(frozen=True)
class DownloadArtifact:
    document: CandidateDocument
    signed_url: str | None = None
    expires_in: int | None = None
    stream: BinaryIO | None = None


def _schedule_deletion_task_safe(document_id: UUID) -> None:
    from apps.storage.tasks import delete_storage_object_task

    try:
        delete_storage_object_task.delay(str(document_id))
    except Exception as exc:
        # Durable reconciliation remains guaranteed because status=DELETING is persisted in PostgreSQL.
        logger.warning(
            "Celery dispatch failed for document %s (%s); pending reconciliation will retry.",
            document_id,
            exc.__class__.__name__,
        )


def execute_document_deletion(
    document_id: UUID,
    *,
    storage: DocumentStorageBackend | None = None,
) -> bool:
    """Idempotently delete a DELETING document's storage object and mark DELETED only when absent."""
    doc = CandidateDocument.objects.filter(id=document_id).first()
    if not doc:
        return True
    if doc.status == DocumentStatus.DELETED:
        return True
    if doc.status != DocumentStatus.DELETING:
        return False

    try:
        backend = storage or get_document_storage(doc.storage_backend)
        backend.delete_object(key=doc.storage_key)
        still_exists = backend.object_exists(key=doc.storage_key)
        if still_exists:
            raise StorageOperationError("Storage object still present after delete_object.")
    except (StorageConfigurationError, StorageOperationError) as exc:
        CandidateDocument.objects.filter(id=doc.id, status=DocumentStatus.DELETING).update(
            deletion_attempts=F("deletion_attempts") + 1,
            last_deletion_error=exc.__class__.__name__[:255],
            updated_at=timezone.now(),
        )
        logger.warning("Storage deletion retry required for document %s (%s)", doc.id, exc.__class__.__name__)
        return False

    CandidateDocument.objects.filter(id=doc.id, status=DocumentStatus.DELETING).update(
        status=DocumentStatus.DELETED,
        is_primary=False,
        deleted_at=doc.deleted_at or timezone.now(),
        last_deletion_error="",
        updated_at=timezone.now(),
    )
    return True


def _revoke_application_consents_for_document(*, doc: CandidateDocument, reason: str) -> None:
    """Explicit domain integration: revoke active application CV consents atomically."""
    from apps.applications.services import revoke_active_consents_for_document

    revoke_active_consents_for_document(
        document=doc,
        actor=doc.candidate_profile.user,
        reason=reason,
    )


def _mark_document_deleting_atomic(
    *,
    locked_profile: JobSeekerProfile,
    doc: CandidateDocument,
) -> None:
    """Mark a document DELETING inside an active transaction and preserve the primary-CV invariant."""
    was_primary = doc.is_primary
    doc.status = DocumentStatus.DELETING
    doc.is_primary = False
    doc.deleted_at = timezone.now()
    doc.save(update_fields=["status", "is_primary", "deleted_at", "updated_at"])
    _revoke_application_consents_for_document(
        doc=doc,
        reason="Underlying CV document deleted by candidate.",
    )

    if was_primary:
        replacement_primary = (
            CandidateDocument.objects.filter(
                candidate_profile=locked_profile,
                category=doc.category,
                status=DocumentStatus.ACTIVE,
                scan_status=ScanStatus.CLEAN,
            )
            .exclude(id=doc.id)
            .order_by("-created_at")
            .first()
        )
        if replacement_primary:
            replacement_primary.is_primary = True
            replacement_primary.save(update_fields=["is_primary", "updated_at"])


def upload_candidate_cv(
    *,
    candidate_profile: JobSeekerProfile,
    uploaded_file: UploadedFile,
    replace_document_id: UUID | None = None,
    storage: DocumentStorageBackend | None = None,
    scanner: DocumentScanner | None = None,
) -> CandidateDocument:
    """Validate, durably record in quarantine, store privately, scan, and conditionally activate a CV."""
    validated = validate_uploaded_cv(uploaded_file)
    backend = storage or get_document_storage()
    active_scanner = scanner or get_document_scanner()
    object_key = generate_opaque_object_key(validated.extension)

    # 1. Enforce quota & replacement target under candidate-level lock and persist durable DB record FIRST
    #    so no crash or storage failure can leave an untracked orphan object.
    with transaction.atomic():
        locked_profile = JobSeekerProfile.objects.select_for_update().get(pk=candidate_profile.pk)
        live_qs = CandidateDocument.objects.filter(
            candidate_profile=locked_profile,
            category=DocumentCategory.CV,
            status__in=[DocumentStatus.ACTIVE, DocumentStatus.QUARANTINED],
        )
        live_count = live_qs.count()
        quarantined_count = live_qs.filter(status=DocumentStatus.QUARANTINED).count()

        if replace_document_id is not None:
            target = CandidateDocument.objects.filter(
                id=replace_document_id,
                candidate_profile=locked_profile,
                category=DocumentCategory.CV,
                status=DocumentStatus.ACTIVE,
            ).first()
            if not target:
                raise DocumentNotFoundError("Target CV to replace was not found.")
            if (
                quarantined_count >= MAX_PENDING_REPLACEMENT_CVS
                or live_count >= MAX_ACTIVE_CVS_PER_CANDIDATE + MAX_PENDING_REPLACEMENT_CVS
            ):
                raise DocumentQuotaExceededError(
                    "A replacement upload is already pending review. Please wait or delete pending CVs first."
                )
        else:
            if live_count >= MAX_ACTIVE_CVS_PER_CANDIDATE:
                raise DocumentQuotaExceededError(
                    f"You can store up to {MAX_ACTIVE_CVS_PER_CANDIDATE} CVs. Delete or replace an existing CV first."
                )

        doc = CandidateDocument.objects.create(
            candidate_profile=locked_profile,
            category=DocumentCategory.CV,
            original_filename=validated.original_filename,
            storage_key=object_key,
            storage_backend=backend.backend_name,
            file_extension=validated.extension,
            mime_type=validated.mime_type,
            file_size_bytes=validated.size_bytes,
            sha256_checksum=validated.sha256_checksum,
            is_primary=False,
            status=DocumentStatus.QUARANTINED,
            scan_status=ScanStatus.PENDING,
        )

    # 2. Upload bytes privately; on failure, transition durable record to DELETING for reconciliation.
    try:
        backend.put_object(
            key=object_key,
            content=validated.content,
            content_type=validated.mime_type,
        )
    except (StorageConfigurationError, StorageOperationError) as exc:
        CandidateDocument.objects.filter(id=doc.id, status=DocumentStatus.QUARANTINED).update(
            status=DocumentStatus.DELETING,
            is_primary=False,
            deleted_at=timezone.now(),
            last_deletion_error=exc.__class__.__name__[:255],
            updated_at=timezone.now(),
        )
        _schedule_deletion_task_safe(doc.id)
        raise

    # Execute decoupled malware scan (fail-closed by default).
    try:
        scan_result = active_scanner.scan(
            storage_key=doc.storage_key,
            content=validated.content,
            mime_type=doc.mime_type,
        )
    except Exception:
        logger.error("Malware scanner error for document %s; failing closed.", doc.id)
        doc.scan_status = ScanStatus.ERROR
        doc.status = DocumentStatus.QUARANTINED
        doc.save(update_fields=["scan_status", "status", "updated_at"])
        return doc

    replaced_doc_id_to_purge: UUID | None = None

    with transaction.atomic():
        locked_profile = JobSeekerProfile.objects.select_for_update().get(pk=candidate_profile.pk)
        doc = CandidateDocument.objects.select_for_update().get(pk=doc.pk)

        if scan_result.status == ScanStatus.CLEAN:
            doc.scan_status = ScanStatus.CLEAN
            doc.status = DocumentStatus.ACTIVE

            if replace_document_id is not None:
                old_doc = (
                    CandidateDocument.objects.select_for_update()
                    .filter(
                        id=replace_document_id,
                        candidate_profile=locked_profile,
                        status=DocumentStatus.ACTIVE,
                    )
                    .first()
                )
                if old_doc:
                    was_old_primary = old_doc.is_primary
                    old_doc.status = DocumentStatus.DELETING
                    old_doc.is_primary = False
                    old_doc.deleted_at = timezone.now()
                    old_doc.save(update_fields=["status", "is_primary", "deleted_at", "updated_at"])
                    _revoke_application_consents_for_document(
                        doc=old_doc,
                        reason="Underlying CV document replaced by candidate.",
                    )
                    replaced_doc_id_to_purge = old_doc.id
                    doc.is_primary = was_old_primary

            has_primary = CandidateDocument.objects.filter(
                candidate_profile=locked_profile,
                category=DocumentCategory.CV,
                status=DocumentStatus.ACTIVE,
                is_primary=True,
            ).exists()
            if not has_primary:
                doc.is_primary = True

            doc.save(update_fields=["scan_status", "status", "is_primary", "updated_at"])

        elif scan_result.status == ScanStatus.INFECTED:
            doc.scan_status = ScanStatus.INFECTED
            doc.status = DocumentStatus.DELETING
            doc.is_primary = False
            doc.deleted_at = timezone.now()
            doc.save(update_fields=["scan_status", "status", "is_primary", "deleted_at", "updated_at"])
            replaced_doc_id_to_purge = doc.id

        elif scan_result.status == ScanStatus.ERROR:
            doc.scan_status = ScanStatus.ERROR
            doc.status = DocumentStatus.QUARANTINED
            doc.save(update_fields=["scan_status", "status", "updated_at"])

        else:
            # PENDING or unknown -> fail closed in QUARANTINED state.
            doc.scan_status = ScanStatus.PENDING
            doc.status = DocumentStatus.QUARANTINED
            doc.save(update_fields=["scan_status", "status", "updated_at"])

    if replaced_doc_id_to_purge is not None:
        deleted = execute_document_deletion(replaced_doc_id_to_purge, storage=backend)
        if not deleted:
            _schedule_deletion_task_safe(replaced_doc_id_to_purge)
        doc.refresh_from_db()

    return doc


@transaction.atomic
def set_primary_cv(
    *,
    candidate_profile: JobSeekerProfile,
    document_id: UUID,
) -> CandidateDocument:
    """Atomically set an ACTIVE, CLEAN CV as the candidate's single primary CV."""
    locked_profile = JobSeekerProfile.objects.select_for_update().get(pk=candidate_profile.pk)
    doc = (
        CandidateDocument.objects.select_for_update()
        .filter(id=document_id, candidate_profile=locked_profile)
        .first()
    )
    if not doc or doc.status in (DocumentStatus.DELETING, DocumentStatus.DELETED):
        raise DocumentNotFoundError("Document not found.")
    if not doc.is_downloadable:
        raise DocumentAccessError("Only active, clean documents can be set as your primary CV.")

    CandidateDocument.objects.filter(
        candidate_profile=locked_profile,
        category=doc.category,
        is_primary=True,
    ).exclude(id=doc.id).update(is_primary=False, updated_at=timezone.now())

    if not doc.is_primary:
        doc.is_primary = True
        doc.save(update_fields=["is_primary", "updated_at"])
    return doc


def prepare_cv_download(
    *,
    candidate_profile: JobSeekerProfile,
    document_id: UUID,
    storage: DocumentStorageBackend | None = None,
) -> DownloadArtifact:
    """Authorize and prepare either a short-lived R2 signed URL or a local file stream."""
    doc = CandidateDocument.objects.filter(
        id=document_id,
        candidate_profile=candidate_profile,
    ).first()
    if not doc or doc.status in (DocumentStatus.DELETING, DocumentStatus.DELETED):
        raise DocumentNotFoundError("Document not found.")
    if not doc.is_downloadable:
        raise DocumentAccessError("This document is not eligible for download.")

    backend = storage or get_document_storage(doc.storage_backend)
    signed_url = backend.generate_download_url(
        key=doc.storage_key,
        filename=doc.original_filename,
        content_type=doc.mime_type,
    )
    if signed_url is not None:
        return DownloadArtifact(
            document=doc,
            signed_url=signed_url,
            expires_in=getattr(backend, "default_ttl", 300),
        )

    stream = backend.open_object(key=doc.storage_key)
    return DownloadArtifact(document=doc, stream=stream)


def delete_candidate_cv(
    *,
    candidate_profile: JobSeekerProfile,
    document_id: UUID,
    storage: DocumentStorageBackend | None = None,
) -> CandidateDocument:
    """Reliably initiate deletion in PostgreSQL, then remove from storage with retry fallback."""
    with transaction.atomic():
        locked_profile = JobSeekerProfile.objects.select_for_update().get(pk=candidate_profile.pk)
        doc = (
            CandidateDocument.objects.select_for_update()
            .filter(id=document_id, candidate_profile=locked_profile)
            .first()
        )
        if not doc or doc.status in (DocumentStatus.DELETING, DocumentStatus.DELETED):
            raise DocumentNotFoundError("Document not found.")

        _mark_document_deleting_atomic(locked_profile=locked_profile, doc=doc)

    deleted = execute_document_deletion(doc.id, storage=storage)
    if not deleted:
        _schedule_deletion_task_safe(doc.id)
    doc.refresh_from_db()
    return doc

