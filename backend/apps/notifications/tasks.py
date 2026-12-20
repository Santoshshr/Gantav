"""Celery tasks for concurrent-safe outbox draining, Brevo webhook reconciliation, and retention."""
from __future__ import annotations

from celery import shared_task
from django.conf import settings

from apps.notifications.outbox import drain_application_outbox
from apps.notifications.webhooks import (
    drain_brevo_webhook_inbox,
    purge_old_brevo_webhook_events,
)


@shared_task(
    bind=True,
    name="apps.notifications.tasks.drain_application_outbox",
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=120,
    time_limit=150,
)
def drain_application_outbox_task(self, batch_size: int | None = None) -> dict[str, int]:
    """Claim and process a bounded batch of due and expired-lease outbox events."""
    effective_batch = batch_size or int(getattr(settings, "OUTBOX_DRAIN_BATCH_SIZE", 15))
    worker_id = f"celery:{self.request.id or 'local'}"
    return drain_application_outbox(batch_size=max(1, min(effective_batch, 50)), worker_id=worker_id)


@shared_task(
    bind=True,
    name="apps.notifications.tasks.process_brevo_webhook_inbox",
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=90,
    time_limit=120,
)
def process_brevo_webhook_inbox_task(self, batch_size: int | None = None) -> dict[str, int]:
    """Claim and reconcile a bounded batch of due and abandoned Brevo webhook events."""
    effective_batch = batch_size or int(getattr(settings, "BREVO_WEBHOOK_BATCH_SIZE", 50))
    return drain_brevo_webhook_inbox(batch_size=max(1, min(effective_batch, 200)))


@shared_task(
    bind=True,
    name="apps.notifications.tasks.purge_old_brevo_webhook_events",
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=60,
    time_limit=90,
)
def purge_old_brevo_webhook_events_task(
    self,
    retention_days: int | None = None,
    batch_size: int = 500,
) -> dict[str, int]:
    """Purge PROCESSED/IGNORED BrevoWebhookEvent rows older than retention_days in bounded batches."""
    deleted = purge_old_brevo_webhook_events(
        retention_days=retention_days,
        batch_size=batch_size,
    )
    return {"deleted": deleted}

