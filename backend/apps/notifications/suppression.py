"""Email deliverability suppression, true rolling 7-day soft-bounce window, and webhook idempotency."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.accounts.models import User
from apps.notifications.models import (
    EmailSuppression,
    EmailSuppressionClearanceAudit,
    SoftBounceEvent,
    SuppressionReason,
    WebhookEventType,
    normalize_email_address,
)

logger = logging.getLogger(__name__)

SOFT_BOUNCE_THRESHOLD = 3
SOFT_BOUNCE_WINDOW = timedelta(days=7)
SOFT_BOUNCE_REVIEW_PERIOD = timedelta(days=7)
MAX_FUTURE_CLOCK_SKEW = timedelta(minutes=5)

PERMANENT_SUPPRESSION_REASONS = frozenset(
    {
        SuppressionReason.HARD_BOUNCE,
        SuppressionReason.INVALID_EMAIL,
        SuppressionReason.SPAM_COMPLAINT,
        SuppressionReason.BLOCKED_REVIEW,
    }
)


def hash_email_address(raw_email: str) -> str:
    """Return SHA-256 hex digest of a normalized email address for PII-minimized inbox storage."""
    normalized = normalize_email_address(raw_email)
    if not normalized:
        raise ValidationError("Recipient email address is required.")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def normalize_provider_message_id(raw_message_id: str) -> str:
    """Normalize Brevo message-id (strip whitespace and surrounding angle brackets)."""
    cleaned = (raw_message_id or "").strip()
    if cleaned.startswith("<") and cleaned.endswith(">") and len(cleaned) > 2:
        cleaned = cleaned[1:-1].strip()
    return cleaned[:128]


def build_brevo_event_key(
    *,
    provider_message_id: str,
    event_type: str,
    recipient_email: str,
    provider_event_at: datetime,
) -> str:
    """Build a deterministic SHA-256 idempotency key for a Brevo transactional webhook event.

    Uses `(normalized_message_id, event_type, recipient_email_hash, ts_event_epoch_seconds)`
    rather than Brevo's webhook configuration `id` (which is not unique per event).
    """
    norm_mid = normalize_provider_message_id(provider_message_id)
    if not norm_mid:
        raise ValidationError("provider_message_id is required to construct a webhook event key.")

    norm_event = (event_type or "").strip().upper()
    if norm_event not in WebhookEventType.values:
        raise ValidationError(f"Unsupported webhook event type '{event_type}'.")

    email_hash = hash_email_address(recipient_email)

    if provider_event_at is None or timezone.is_naive(provider_event_at):
        raise ValidationError("Timezone-aware provider_event_at is required.")

    ts_seconds = int(provider_event_at.timestamp())
    canonical = f"{norm_mid}|{norm_event}|{email_hash}|{ts_seconds}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_active_suppression(raw_email: str) -> EmailSuppression | None:
    """Return active EmailSuppression record for the normalized email, if any."""
    normalized = normalize_email_address(raw_email)
    if not normalized:
        return None
    return EmailSuppression.objects.filter(email=normalized, is_active=True).first()


def _lock_or_create_suppression(
    *,
    normalized_email: str,
    user: User | None = None,
) -> EmailSuppression:
    """PostgreSQL concurrency-safe upsert + exclusive row lock.

    Executes INSERT ... ON CONFLICT DO NOTHING via `bulk_create(ignore_conflicts=True)`,
    then acquires `SELECT ... FOR UPDATE` on the persisted row so simultaneous first-time
    inserts strictly serialize before any state or counter mutation.
    Must be called inside `@transaction.atomic`.
    """
    EmailSuppression.objects.bulk_create(
        [EmailSuppression(email=normalized_email, user=user)],
        ignore_conflicts=True,
    )
    obj = EmailSuppression.objects.select_for_update().get(email=normalized_email)
    if user is not None and obj.user_id is None:
        obj.user = user
    return obj


@transaction.atomic
def record_permanent_suppression(
    *,
    email: str,
    reason: str,
    user: User | None = None,
    occurred_at: datetime | None = None,
) -> EmailSuppression:
    """Immediately suppress an email address for hard bounce, invalid email, spam, or block."""
    normalized = normalize_email_address(email)
    if not normalized:
        raise ValidationError("Email address is required.")
    if reason not in PERMANENT_SUPPRESSION_REASONS:
        raise ValidationError(f"Invalid permanent suppression reason '{reason}'.")

    current_time = timezone.now()
    now = occurred_at or current_time
    if timezone.is_naive(now):
        raise ValidationError("Timezone-aware occurred_at is required.")
    if now > current_time + MAX_FUTURE_CLOCK_SKEW:
        raise ValidationError(
            "Suppression timestamp cannot be more than 5 minutes in the future."
        )

    obj = _lock_or_create_suppression(normalized_email=normalized, user=user)
    # Spam complaints take permanent precedence over other reasons.
    if obj.reason != SuppressionReason.SPAM_COMPLAINT or reason == SuppressionReason.SPAM_COMPLAINT:
        obj.reason = reason
    obj.is_active = True
    if obj.suppressed_at is None:
        obj.suppressed_at = now
    obj.cleared_at = None
    obj.cleared_by = None
    obj.clearance_reason = ""
    obj.save(
        update_fields=[
            "user",
            "reason",
            "is_active",
            "suppressed_at",
            "cleared_at",
            "cleared_by",
            "clearance_reason",
            "updated_at",
        ]
    )
    logger.warning("Email suppression activated: suppression_id=%s reason=%s", obj.id, obj.reason)
    return obj


@transaction.atomic
def record_soft_bounce(
    *,
    email: str,
    user: User | None = None,
    occurred_at: datetime | None = None,
    provider_event_key: str | None = None,
) -> EmailSuppression:
    """Record a genuine soft bounce using a true rolling 7-day window.

    Activates temporary suppression (REPEATED_SOFT_BOUNCE) when >= 3 distinct soft-bounce
    events fall within `[now - 7 days, now]`. Duplicate `provider_event_key` values are ignored.
    Never downgrades an existing permanent suppression.
    """
    normalized = normalize_email_address(email)
    if not normalized:
        raise ValidationError("Email address is required.")

    current_time = timezone.now()
    now = occurred_at or current_time
    if timezone.is_naive(now):
        raise ValidationError("Timezone-aware occurred_at is required.")
    if now > current_time + MAX_FUTURE_CLOCK_SKEW:
        raise ValidationError(
            "Soft-bounce timestamp cannot be more than 5 minutes in the future."
        )

    obj = _lock_or_create_suppression(normalized_email=normalized, user=user)

    cleaned_key = (provider_event_key or "").strip()[:64] or None
    if cleaned_key is not None:
        SoftBounceEvent.objects.bulk_create(
            [
                SoftBounceEvent(
                    suppression=obj,
                    provider_event_key=cleaned_key,
                    occurred_at=now,
                )
            ],
            ignore_conflicts=True,
        )
    else:
        SoftBounceEvent.objects.create(suppression=obj, occurred_at=now)

    # Never downgrade an existing permanent suppression (HARD_BOUNCE / SPAM_COMPLAINT / etc.).
    if obj.is_active and obj.reason in PERMANENT_SUPPRESSION_REASONS:
        obj.last_soft_bounce_at = max(obj.last_soft_bounce_at, now) if obj.last_soft_bounce_at else now
        obj.save(update_fields=["user", "last_soft_bounce_at", "updated_at"])
        return obj

    latest_recorded = (
        SoftBounceEvent.objects.filter(suppression=obj, reset_at__isnull=True).aggregate(
            latest=Max("occurred_at")
        )["latest"]
        or now
    )
    window_end = max(now, latest_recorded)
    window_start = window_end - SOFT_BOUNCE_WINDOW
    window_events = SoftBounceEvent.objects.filter(
        suppression=obj,
        reset_at__isnull=True,
        occurred_at__gte=window_start,
        occurred_at__lte=window_end,
    ).order_by("occurred_at")

    rolling_count = window_events.count()
    oldest_in_window = window_events.values_list("occurred_at", flat=True).first()
    latest_in_window = window_events.values_list("occurred_at", flat=True).last()

    obj.soft_bounce_count = rolling_count
    obj.first_soft_bounce_at = oldest_in_window
    obj.last_soft_bounce_at = latest_in_window or now

    if rolling_count >= SOFT_BOUNCE_THRESHOLD:
        obj.is_active = True
        obj.reason = SuppressionReason.REPEATED_SOFT_BOUNCE
        if obj.suppressed_at is None:
            obj.suppressed_at = now
        obj.review_after = now + SOFT_BOUNCE_REVIEW_PERIOD
        logger.warning(
            "Temporary email suppression activated after repeated soft bounces: suppression_id=%s count=%d",
            obj.id,
            rolling_count,
        )

    obj.save(
        update_fields=[
            "user",
            "is_active",
            "reason",
            "soft_bounce_count",
            "first_soft_bounce_at",
            "last_soft_bounce_at",
            "suppressed_at",
            "review_after",
            "updated_at",
        ]
    )
    return obj


@transaction.atomic
def record_confirmed_delivery(*, email: str, occurred_at: datetime | None = None) -> None:
    """Reset active soft-bounce history upon confirmed mailbox delivery.

    Never auto-clears active HARD_BOUNCE, INVALID_EMAIL, SPAM_COMPLAINT, or BLOCKED_REVIEW suppressions.
    """
    normalized = normalize_email_address(email)
    if not normalized:
        return
    obj = EmailSuppression.objects.select_for_update().filter(email=normalized).first()
    if obj is None:
        return
    now = occurred_at or timezone.now()
    SoftBounceEvent.objects.filter(suppression=obj, reset_at__isnull=True).update(reset_at=now)
    if obj.soft_bounce_count > 0 or obj.first_soft_bounce_at is not None:
        obj.soft_bounce_count = 0
        obj.first_soft_bounce_at = None
        obj.last_soft_bounce_at = None
        obj.save(
            update_fields=[
                "soft_bounce_count",
                "first_soft_bounce_at",
                "last_soft_bounce_at",
                "updated_at",
            ]
        )


@transaction.atomic
def clear_email_suppression(
    *,
    suppression: EmailSuppression,
    admin_user: User,
    reason: str,
) -> EmailSuppression:
    """Audited superadmin-only clearance of an email suppression with append-only audit record."""
    if not (admin_user and admin_user.is_active and admin_user.is_superuser):
        raise PermissionDenied("Only active superadmins may clear email suppressions.")
    cleaned_reason = (reason or "").strip()
    if len(cleaned_reason) < 5:
        raise ValidationError("A clearance reason of at least 5 characters is required.")

    locked = EmailSuppression.objects.select_for_update().get(pk=suppression.pk)
    now = timezone.now()
    prev_reason = locked.reason
    prev_is_active = locked.is_active

    EmailSuppressionClearanceAudit.objects.create(
        suppression=locked,
        previous_reason=prev_reason,
        previous_is_active=prev_is_active,
        cleared_by=admin_user,
        clearance_reason=cleaned_reason[:255],
        cleared_at=now,
    )

    SoftBounceEvent.objects.filter(suppression=locked, reset_at__isnull=True).update(reset_at=now)
    locked.is_active = False
    locked.cleared_at = now
    locked.cleared_by = admin_user
    locked.clearance_reason = cleaned_reason[:255]
    locked.soft_bounce_count = 0
    locked.first_soft_bounce_at = None
    locked.last_soft_bounce_at = None
    locked.save(
        update_fields=[
            "is_active",
            "cleared_at",
            "cleared_by",
            "clearance_reason",
            "soft_bounce_count",
            "first_soft_bounce_at",
            "last_soft_bounce_at",
            "updated_at",
        ]
    )
    logger.info(
        "Superadmin cleared email suppression: suppression_id=%s admin_id=%s",
        locked.id,
        admin_user.id,
    )
    return locked
