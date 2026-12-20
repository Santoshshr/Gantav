"""Operational health inspection command for the transactional outbox, webhooks, and suppressions."""
from __future__ import annotations

import json
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Count, Sum
from django.utils import timezone

from apps.applications.constants import OutboxEventStatus
from apps.applications.models import ApplicationOutboxEvent
from apps.notifications.models import (
    BrevoWebhookEvent,
    EmailSuppression,
    NotificationDelivery,
    NotificationDeliveryStatus,
    ProviderDeliveryStatus,
    SuppressionReason,
    WebhookProcessingStatus,
)


class Command(BaseCommand):
    help = "Report privacy-safe operational health metrics for the outbox, webhooks, and email suppressions."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Emit machine-readable JSON output.",
        )

    def handle(self, *args, **options) -> None:
        now = timezone.now()
        window_24h = now - timedelta(hours=24)

        pending_qs = ApplicationOutboxEvent.objects.filter(status=OutboxEventStatus.PENDING)
        pending_count = pending_qs.count()
        oldest_pending = pending_qs.order_by("created_at").values_list("created_at", flat=True).first()
        oldest_pending_age_seconds = (
            int((now - oldest_pending).total_seconds()) if oldest_pending is not None else 0
        )

        processing_count = ApplicationOutboxEvent.objects.filter(
            status=OutboxEventStatus.PROCESSING
        ).count()
        expired_lease_count = ApplicationOutboxEvent.objects.filter(
            status=OutboxEventStatus.PROCESSING,
            lease_expires_at__lt=now,
        ).count()
        dead_letter_count = ApplicationOutboxEvent.objects.filter(
            status__in=[OutboxEventStatus.DEAD_LETTER, OutboxEventStatus.FAILED]
        ).count()
        total_retries = (
            ApplicationOutboxEvent.objects.filter(attempts__gt=1).aggregate(total=Sum("attempts"))[
                "total"
            ]
            or 0
        )

        deliveries_24h = NotificationDelivery.objects.filter(created_at__gte=window_24h)
        delivery_sent_24h = deliveries_24h.filter(status=NotificationDeliveryStatus.SENT).count()
        delivery_failed_24h = deliveries_24h.filter(status=NotificationDeliveryStatus.FAILED).count()
        delivery_skipped_24h = deliveries_24h.filter(
            status=NotificationDeliveryStatus.SKIPPED
        ).count()
        delivery_suppressed_24h = deliveries_24h.filter(
            status=NotificationDeliveryStatus.SUPPRESSED
        ).count()

        provider_status_counts_24h = {
            "delivered": deliveries_24h.filter(
                provider_status=ProviderDeliveryStatus.DELIVERED
            ).count(),
            "deferred": deliveries_24h.filter(
                provider_status=ProviderDeliveryStatus.DEFERRED
            ).count(),
            "soft_bounce": deliveries_24h.filter(
                provider_status=ProviderDeliveryStatus.SOFT_BOUNCE
            ).count(),
            "hard_bounce": deliveries_24h.filter(
                provider_status=ProviderDeliveryStatus.HARD_BOUNCE
            ).count(),
            "invalid_email": deliveries_24h.filter(
                provider_status=ProviderDeliveryStatus.INVALID_EMAIL
            ).count(),
            "blocked": deliveries_24h.filter(
                provider_status=ProviderDeliveryStatus.BLOCKED
            ).count(),
            "spam": deliveries_24h.filter(provider_status=ProviderDeliveryStatus.SPAM).count(),
            "unsubscribed": deliveries_24h.filter(
                provider_status=ProviderDeliveryStatus.UNSUBSCRIBED
            ).count(),
        }

        webhook_pending_qs = BrevoWebhookEvent.objects.filter(
            processing_status=WebhookProcessingStatus.PENDING
        )
        webhook_pending = webhook_pending_qs.count()
        oldest_webhook_pending = (
            webhook_pending_qs.order_by("created_at").values_list("created_at", flat=True).first()
        )
        oldest_webhook_pending_age_seconds = (
            int((now - oldest_webhook_pending).total_seconds())
            if oldest_webhook_pending is not None
            else 0
        )
        webhook_processing = BrevoWebhookEvent.objects.filter(
            processing_status=WebhookProcessingStatus.PROCESSING
        ).count()
        webhook_processed = BrevoWebhookEvent.objects.filter(
            processing_status=WebhookProcessingStatus.PROCESSED
        ).count()
        webhook_ignored = BrevoWebhookEvent.objects.filter(
            processing_status=WebhookProcessingStatus.IGNORED
        ).count()
        webhook_dead_letter = BrevoWebhookEvent.objects.filter(
            processing_status=WebhookProcessingStatus.DEAD_LETTER
        ).count()

        active_suppressions_qs = EmailSuppression.objects.filter(is_active=True)
        active_suppressions = active_suppressions_qs.count()
        suppression_breakdown = {
            "hard_bounce": active_suppressions_qs.filter(
                reason=SuppressionReason.HARD_BOUNCE
            ).count(),
            "invalid_email": active_suppressions_qs.filter(
                reason=SuppressionReason.INVALID_EMAIL
            ).count(),
            "spam_complaint": active_suppressions_qs.filter(
                reason=SuppressionReason.SPAM_COMPLAINT
            ).count(),
            "repeated_soft_bounce": active_suppressions_qs.filter(
                reason=SuppressionReason.REPEATED_SOFT_BOUNCE
            ).count(),
            "blocked_review": active_suppressions_qs.filter(
                reason=SuppressionReason.BLOCKED_REVIEW
            ).count(),
        }

        recent_errors = list(
            deliveries_24h.exclude(error_code="")
            .values("error_code")
            .annotate(count=Count("id"))
            .order_by("-count")[:10]
        )

        report = {
            "timestamp": now.isoformat(),
            "outbox": {
                "pending_count": pending_count,
                "oldest_pending_age_seconds": oldest_pending_age_seconds,
                "processing_count": processing_count,
                "expired_lease_count": expired_lease_count,
                "dead_letter_count": dead_letter_count,
                "retried_event_attempts": total_retries,
            },
            "deliveries_24h": {
                "sent": delivery_sent_24h,
                "failed": delivery_failed_24h,
                "skipped": delivery_skipped_24h,
                "suppressed": delivery_suppressed_24h,
                "provider_reconciled": provider_status_counts_24h,
                "recent_error_codes": recent_errors,
            },
            "webhooks": {
                "pending_count": webhook_pending,
                "oldest_pending_age_seconds": oldest_webhook_pending_age_seconds,
                "processing_count": webhook_processing,
                "processed_count": webhook_processed,
                "ignored_count": webhook_ignored,
                "dead_letter_count": webhook_dead_letter,
            },
            "suppressions": {
                "active_count": active_suppressions,
                "by_reason": suppression_breakdown,
            },
        }

        if options.get("as_json"):
            self.stdout.write(json.dumps(report, indent=2))
            return

        self.stdout.write("GANTAV Outbox Health Summary")
        self.stdout.write(
            f"  Pending events:       {pending_count} (oldest age: {oldest_pending_age_seconds}s)"
        )
        self.stdout.write(
            f"  Processing events:    {processing_count} (expired leases: {expired_lease_count})"
        )
        self.stdout.write(f"  Dead-letter events:   {dead_letter_count}")
        self.stdout.write(f"  Retried attempts:     {total_retries}")
        self.stdout.write(
            f"  Deliveries (24h):     sent={delivery_sent_24h} failed={delivery_failed_24h} "
            f"skipped={delivery_skipped_24h} suppressed={delivery_suppressed_24h}"
        )
        self.stdout.write(
            f"  Webhook inbox:        pending={webhook_pending} "
            f"(oldest age: {oldest_webhook_pending_age_seconds}s) "
            f"processing={webhook_processing} processed={webhook_processed} "
            f"ignored={webhook_ignored} dead_letter={webhook_dead_letter}"
        )
        self.stdout.write(
            f"  Active suppressions:  total={active_suppressions} "
            f"(hard_bounce={suppression_breakdown['hard_bounce']}, "
            f"invalid_email={suppression_breakdown['invalid_email']}, "
            f"spam={suppression_breakdown['spam_complaint']}, "
            f"soft_bounce={suppression_breakdown['repeated_soft_bounce']})"
        )
        if recent_errors:
            formatted = ", ".join(f"{row['error_code']}={row['count']}" for row in recent_errors)
            self.stdout.write(f"  Recent error codes:   {formatted}")
