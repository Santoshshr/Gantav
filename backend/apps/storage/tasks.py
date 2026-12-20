"""Idempotent Celery tasks for reliable storage deletion and reconciliation."""
import logging
from datetime import timedelta
from uuid import UUID

from celery import shared_task
from django.utils import timezone

from apps.storage.models import CandidateDocument, DocumentStatus, ScanStatus
from apps.storage.services import execute_document_deletion

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    name="apps.storage.tasks.delete_storage_object",
    max_retries=5,
    default_retry_delay=60,
)
def delete_storage_object_task(self, document_id: str) -> str:
    """Retryable, idempotent deletion of a DELETING CandidateDocument's storage object."""
    doc_uuid = UUID(document_id)
    deleted = execute_document_deletion(doc_uuid)
    if not deleted:
        countdown = min(60 * (2**self.request.retries), 900)
        raise self.retry(countdown=countdown)
    return f"deleted:{document_id}"


@shared_task(name="apps.storage.tasks.reconcile_pending_deletions")
def reconcile_pending_deletions_task(limit: int = 100) -> dict[str, int]:
    """Reconcile any DELETING records left pending by transient storage or broker failures."""
    pending_ids = list(
        CandidateDocument.objects.filter(status=DocumentStatus.DELETING)
        .order_by("updated_at")
        .values_list("id", flat=True)[:limit]
    )
    succeeded = 0
    failed = 0
    for doc_id in pending_ids:
        if execute_document_deletion(doc_id):
            succeeded += 1
        else:
            failed += 1
    logger.info("Reconciled pending deletions: succeeded=%d failed=%d", succeeded, failed)
    return {"processed": len(pending_ids), "succeeded": succeeded, "failed": failed}


@shared_task(name="apps.storage.tasks.cleanup_failed_quarantined_documents")
def cleanup_failed_quarantined_documents_task(older_than_hours: int = 24, limit: int = 100) -> dict[str, int]:
    """Safely purge verified INFECTED or FAILED documents older than threshold."""
    cutoff = timezone.now() - timedelta(hours=older_than_hours)
    candidates = CandidateDocument.objects.filter(
        status__in=[DocumentStatus.QUARANTINED, DocumentStatus.FAILED],
        scan_status__in=[ScanStatus.INFECTED, ScanStatus.ERROR],
        updated_at__lt=cutoff,
    ).order_by("updated_at")[:limit]

    purged = 0
    for doc in candidates:
        doc.status = DocumentStatus.DELETING
        doc.is_primary = False
        doc.deleted_at = timezone.now()
        doc.save(update_fields=["status", "is_primary", "deleted_at", "updated_at"])
        if execute_document_deletion(doc.id):
            purged += 1
    logger.info("Cleaned up failed/infected documents: purged=%d", purged)
    return {"purged": purged}

