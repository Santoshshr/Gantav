"""Brevo transactional webhook validation, durable inbox ingestion, reconciliation, and retention."""
from __future__ import annotations

import logging
import math
import random
import re
import time
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.notifications.models import (
    BrevoWebhookEvent,
    NotificationDelivery,
    ProviderDeliveryStatus,
    SuppressionReason,
    WebhookEventType,
    WebhookProcessingStatus,
    normalize_email_address,
)
from apps.notifications.suppression import (
    MAX_FUTURE_CLOCK_SKEW,
    build_brevo_event_key,
    hash_email_address,
    normalize_provider_message_id,
    record_confirmed_delivery,
    record_permanent_suppression,
    record_soft_bounce,
)

logger = logging.getLogger(__name__)

# Bounded exponential backoff schedule for webhook reconciliation retries (15s -> 1m -> 5m -> 15m -> 1h)
WEBHOOK_BACKOFF_SCHEDULE_SECONDS = (15, 60, 300, 900, 3600)
WEBHOOK_UNMATCHED_RETRY_LIMIT = 2
WEBHOOK_UNMATCHED_RETRY_DELAY_SECONDS = 15
MAX_DEAD_LETTER_SWEEPS_PER_CLAIM = 50


def generate_webhook_claim_token() -> str:
    """Generate a fresh canonical lowercase UUID4 claim token for webhook worker fencing."""
    return str(uuid.uuid4())


def _is_valid_canonical_uuid4(token: Any) -> bool:
    """Return True only for a canonical lowercase 36-character UUID4 string."""
    if not isinstance(token, str) or len(token) != 36:
        return False
    try:
        parsed = UUID(token, version=4)
    except (ValueError, AttributeError, TypeError):
        return False
    return str(parsed) == token


def _has_valid_active_claim(
    event: BrevoWebhookEvent | None,
    *,
    expected_claim_token: str,
    now: datetime,
) -> bool:
    """Verify PROCESSING status, valid canonical UUID4 ownership, and unexpired lease."""
    if event is None:
        return False
    if event.processing_status != WebhookProcessingStatus.PROCESSING:
        return False
    if not _is_valid_canonical_uuid4(event.locked_by):
        return False
    if event.locked_by != expected_claim_token:
        return False
    if event.lease_expires_at is None or event.lease_expires_at < now:
        return False
    return True

# Explicit mapping of Brevo transactional webhook event names to normalized WebhookEventType values.
# Informational/marketing events (e.g. request, sent, opened, click) are intentionally excluded
# and safely acknowledged as "ignored" without persisting inbox noise.
BREVO_EVENT_TYPE_MAP: dict[str, str] = {
    "delivered": WebhookEventType.DELIVERED,
    "deferred": WebhookEventType.DEFERRED,
    "soft_bounce": WebhookEventType.SOFT_BOUNCE,
    "softbounce": WebhookEventType.SOFT_BOUNCE,
    "hard_bounce": WebhookEventType.HARD_BOUNCE,
    "hardbounce": WebhookEventType.HARD_BOUNCE,
    "invalid_email": WebhookEventType.INVALID_EMAIL,
    "invalid": WebhookEventType.INVALID_EMAIL,
    "blocked": WebhookEventType.BLOCKED,
    "spam": WebhookEventType.SPAM,
    "complaint": WebhookEventType.SPAM,
    "unsubscribed": WebhookEventType.UNSUBSCRIBED,
    "error": WebhookEventType.ERROR,
}

# Mapping from reconciled WebhookEventType to NotificationDelivery.provider_status
EVENT_TO_PROVIDER_STATUS: dict[str, str] = {
    WebhookEventType.DELIVERED: ProviderDeliveryStatus.DELIVERED,
    WebhookEventType.DEFERRED: ProviderDeliveryStatus.DEFERRED,
    WebhookEventType.SOFT_BOUNCE: ProviderDeliveryStatus.SOFT_BOUNCE,
    WebhookEventType.HARD_BOUNCE: ProviderDeliveryStatus.HARD_BOUNCE,
    WebhookEventType.INVALID_EMAIL: ProviderDeliveryStatus.INVALID_EMAIL,
    WebhookEventType.BLOCKED: ProviderDeliveryStatus.BLOCKED,
    WebhookEventType.SPAM: ProviderDeliveryStatus.SPAM,
    WebhookEventType.UNSUBSCRIBED: ProviderDeliveryStatus.UNSUBSCRIBED,
}

# Explicit event-specific allowed current provider statuses for each incoming webhook event.
# This avoids numeric-only rank tables and enforces domain-specific delivery state transitions.
ALLOWED_PREVIOUS_PROVIDER_STATUSES: dict[str, frozenset[str]] = {
    # DEFERRED never downgrades DELIVERED, SOFT_BOUNCE, or any terminal/confirmed state.
    WebhookEventType.DEFERRED: frozenset(
        {
            "",
            ProviderDeliveryStatus.ACCEPTED,
            ProviderDeliveryStatus.DEFERRED,
        }
    ),
    # SOFT_BOUNCE never downgrades DELIVERED or permanent/terminal states.
    WebhookEventType.SOFT_BOUNCE: frozenset(
        {
            "",
            ProviderDeliveryStatus.ACCEPTED,
            ProviderDeliveryStatus.DEFERRED,
            ProviderDeliveryStatus.SOFT_BOUNCE,
        }
    ),
    # BLOCKED is separately classified; never downgrades DELIVERED, HARD_BOUNCE, INVALID_EMAIL, or SPAM.
    WebhookEventType.BLOCKED: frozenset(
        {
            "",
            ProviderDeliveryStatus.ACCEPTED,
            ProviderDeliveryStatus.DEFERRED,
            ProviderDeliveryStatus.SOFT_BOUNCE,
            ProviderDeliveryStatus.BLOCKED,
        }
    ),
    # DELIVERED confirms mailbox delivery; never overwrites HARD_BOUNCE, INVALID_EMAIL, SPAM, or UNSUBSCRIBED.
    WebhookEventType.DELIVERED: frozenset(
        {
            "",
            ProviderDeliveryStatus.ACCEPTED,
            ProviderDeliveryStatus.DEFERRED,
            ProviderDeliveryStatus.SOFT_BOUNCE,
            ProviderDeliveryStatus.DELIVERED,
        }
    ),
    # HARD_BOUNCE / INVALID_EMAIL represent permanent delivery failure.
    WebhookEventType.HARD_BOUNCE: frozenset(
        {
            "",
            ProviderDeliveryStatus.ACCEPTED,
            ProviderDeliveryStatus.DEFERRED,
            ProviderDeliveryStatus.SOFT_BOUNCE,
            ProviderDeliveryStatus.BLOCKED,
            ProviderDeliveryStatus.HARD_BOUNCE,
        }
    ),
    WebhookEventType.INVALID_EMAIL: frozenset(
        {
            "",
            ProviderDeliveryStatus.ACCEPTED,
            ProviderDeliveryStatus.DEFERRED,
            ProviderDeliveryStatus.SOFT_BOUNCE,
            ProviderDeliveryStatus.BLOCKED,
            ProviderDeliveryStatus.INVALID_EMAIL,
        }
    ),
    # SPAM complaints can arrive after DELIVERED (recipient marks delivered email as spam).
    WebhookEventType.SPAM: frozenset(
        {
            "",
            ProviderDeliveryStatus.ACCEPTED,
            ProviderDeliveryStatus.DEFERRED,
            ProviderDeliveryStatus.SOFT_BOUNCE,
            ProviderDeliveryStatus.DELIVERED,
            ProviderDeliveryStatus.BLOCKED,
            ProviderDeliveryStatus.UNSUBSCRIBED,
            ProviderDeliveryStatus.SPAM,
        }
    ),
    # UNSUBSCRIBED can arrive after DELIVERED; distinct from SPAM and never overwrites SPAM.
    WebhookEventType.UNSUBSCRIBED: frozenset(
        {
            "",
            ProviderDeliveryStatus.ACCEPTED,
            ProviderDeliveryStatus.DEFERRED,
            ProviderDeliveryStatus.SOFT_BOUNCE,
            ProviderDeliveryStatus.DELIVERED,
            ProviderDeliveryStatus.UNSUBSCRIBED,
        }
    ),
}

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _sanitize_reason(raw_reason: Any) -> str:
    """Sanitize optional Brevo reason string for compact, control-character-free storage."""
    if not isinstance(raw_reason, str):
        return ""
    cleaned = _CONTROL_CHARS_RE.sub(" ", raw_reason).strip()
    return cleaned[:128]


def _parse_numeric_timestamp(value: Any, *, milliseconds: bool = False) -> datetime | None:
    """Parse a Unix epoch timestamp (int/float) into a timezone-aware UTC datetime."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    seconds = float(value) / 1000.0 if milliseconds else float(value)
    try:
        return datetime.fromtimestamp(seconds, tz=dt_timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def parse_brevo_event_timestamp(payload: dict[str, Any]) -> datetime:
    """Extract and validate the Brevo event occurrence timestamp in UTC.

    Prefers `ts_event` (Unix seconds UTC), falling back to `ts` (Unix seconds),
    `ts_epoch` (Unix milliseconds), and finally ISO-8601 `date`.
    Rejects missing/malformed timestamps, future timestamps beyond 5 minutes,
    and timestamps older than `BREVO_WEBHOOK_MAX_AGE_DAYS`.
    """
    parsed: datetime | None = None

    if "ts_event" in payload and payload["ts_event"] is not None:
        parsed = _parse_numeric_timestamp(payload["ts_event"], milliseconds=False)
        if parsed is None:
            raise ValidationError("Invalid 'ts_event' timestamp.")
    elif "ts" in payload and payload["ts"] is not None:
        parsed = _parse_numeric_timestamp(payload["ts"], milliseconds=False)
        if parsed is None:
            raise ValidationError("Invalid 'ts' timestamp.")
    elif "ts_epoch" in payload and payload["ts_epoch"] is not None:
        parsed = _parse_numeric_timestamp(payload["ts_epoch"], milliseconds=True)
        if parsed is None:
            raise ValidationError("Invalid 'ts_epoch' timestamp.")
    elif "date" in payload and payload["date"] is not None:
        raw_date = payload["date"]
        if not isinstance(raw_date, str) or not raw_date.strip():
            raise ValidationError("Invalid 'date' timestamp.")
        try:
            iso_str = raw_date.strip().replace("Z", "+00:00")
            candidate = datetime.fromisoformat(iso_str)
            if timezone.is_naive(candidate):
                candidate = candidate.replace(tzinfo=dt_timezone.utc)
            parsed = candidate.astimezone(dt_timezone.utc)
        except ValueError as exc:
            raise ValidationError("Invalid 'date' timestamp.") from exc

    if parsed is None:
        raise ValidationError("Missing event timestamp ('ts_event', 'ts', 'ts_epoch', or 'date').")

    now = timezone.now()
    if parsed > now + MAX_FUTURE_CLOCK_SKEW:
        raise ValidationError("Webhook event timestamp cannot be more than 5 minutes in the future.")

    max_age_days = max(1, int(getattr(settings, "BREVO_WEBHOOK_MAX_AGE_DAYS", 30)))
    if parsed < now - timedelta(days=max_age_days):
        raise ValidationError("Webhook event timestamp is outside the accepted replay window.")

    return parsed


def _schedule_webhook_inbox_processing() -> None:
    """Best-effort wake-up of Celery webhook reconciliation worker after DB commit."""
    try:
        from apps.notifications.tasks import process_brevo_webhook_inbox_task

        process_brevo_webhook_inbox_task.delay()
    except Exception:
        logger.warning(
            "Failed to enqueue Brevo webhook inbox task; Beat recovery sweep will process it.",
            exc_info=True,
        )


def ingest_brevo_webhook_payload(payload: dict[str, Any]) -> tuple[str, BrevoWebhookEvent | None]:
    """Validate, normalize, and durably persist a Brevo transactional webhook event.

    Returns `(outcome, event)` where outcome is:
      - `"accepted"`: new durable `BrevoWebhookEvent` persisted and worker wake-up scheduled.
      - `"duplicate"`: duplicate `provider_event_key` safely acknowledged without re-processing.
      - `"ignored"`: unsupported informational event safely acknowledged without persistence.

    Raises `ValidationError` for malformed payloads, invalid emails, missing message IDs,
    or out-of-window timestamps.
    """
    if not isinstance(payload, dict):
        raise ValidationError("Webhook payload must be a JSON object.")

    raw_event = payload.get("event")
    if not isinstance(raw_event, str) or not raw_event.strip():
        raise ValidationError("Missing or invalid 'event' field.")

    normalized_event_name = raw_event.strip().lower()
    event_type = BREVO_EVENT_TYPE_MAP.get(normalized_event_name)
    if event_type is None:
        logger.info("Ignoring unsupported Brevo webhook event type: %s", normalized_event_name[:64])
        return ("ignored", None)

    raw_email = payload.get("email")
    if not isinstance(raw_email, str) or not raw_email.strip():
        raise ValidationError("Missing or invalid 'email' field.")
    normalized_email = normalize_email_address(raw_email)
    try:
        validate_email(normalized_email)
    except ValidationError as exc:
        raise ValidationError("Invalid 'email' address format.") from exc

    raw_message_id = payload.get("message-id")
    if raw_message_id is None:
        raw_message_id = payload.get("message_id")
    if not isinstance(raw_message_id, str) or not raw_message_id.strip():
        raise ValidationError("Missing or invalid 'message-id' field.")
    provider_message_id = normalize_provider_message_id(raw_message_id)
    if not provider_message_id:
        raise ValidationError("Invalid 'message-id' field.")

    provider_event_at = parse_brevo_event_timestamp(payload)
    recipient_email_hash = hash_email_address(normalized_email)
    provider_event_key = build_brevo_event_key(
        provider_message_id=provider_message_id,
        event_type=event_type,
        recipient_email=normalized_email,
        provider_event_at=provider_event_at,
    )
    reason_code = _sanitize_reason(payload.get("reason"))

    try:
        with transaction.atomic():
            event = BrevoWebhookEvent.objects.create(
                provider_event_key=provider_event_key,
                provider_message_id=provider_message_id,
                event_type=event_type,
                recipient_email_hash=recipient_email_hash,
                provider_event_at=provider_event_at,
                reason_code=reason_code,
                processing_status=WebhookProcessingStatus.PENDING,
            )
            transaction.on_commit(_schedule_webhook_inbox_processing)
        return ("accepted", event)
    except IntegrityError:
        existing = BrevoWebhookEvent.objects.filter(provider_event_key=provider_event_key).first()
        if existing is None:
            raise
        return ("duplicate", existing)


def compute_webhook_next_attempt_at(*, attempt_number: int, now: datetime) -> datetime:
    """Compute bounded exponential backoff with small jitter for webhook reconciliation retries."""
    idx = max(0, min(attempt_number - 1, len(WEBHOOK_BACKOFF_SCHEDULE_SECONDS) - 1))
    base_delay = WEBHOOK_BACKOFF_SCHEDULE_SECONDS[idx]
    jitter = random.uniform(0.0, min(10.0, base_delay * 0.1))
    return now + timedelta(seconds=base_delay + jitter)


def claim_next_webhook_event(
    *,
    lease_seconds: int = 180,
    max_attempts: int = 5,
) -> tuple[UUID, str] | None:
    """Atomically claim one due PENDING or abandoned PROCESSING webhook event via SKIP LOCKED.

    Enforces `max_attempts` during crash recovery: abandoned PROCESSING rows (or due rows)
    whose `attempts >= max_attempts` are transitioned directly to DEAD_LETTER without
    incrementing `attempts` again, then the loop continues to the next eligible row.
    Returns `(event_id, claim_token)` with a fresh canonical UUID4 claim token.
    """
    effective_lease = max(30, int(lease_seconds))
    effective_max_attempts = max(1, min(int(max_attempts), 20))

    for _ in range(MAX_DEAD_LETTER_SWEEPS_PER_CLAIM):
        with transaction.atomic():
            now = timezone.now()
            event = (
                BrevoWebhookEvent.objects.select_for_update(skip_locked=True)
                .filter(
                    Q(processing_status=WebhookProcessingStatus.PENDING, next_attempt_at__isnull=True)
                    | Q(processing_status=WebhookProcessingStatus.PENDING, next_attempt_at__lte=now)
                    | Q(
                        processing_status=WebhookProcessingStatus.PROCESSING,
                        lease_expires_at__isnull=True,
                    )
                    | Q(
                        processing_status=WebhookProcessingStatus.PROCESSING,
                        lease_expires_at__lt=now,
                    )
                )
                .order_by("created_at")
                .first()
            )
            if event is None:
                return None

            if event.attempts >= effective_max_attempts:
                reason = (
                    "Exceeded max attempts after repeated worker crashes."
                    if event.processing_status == WebhookProcessingStatus.PROCESSING
                    else "Exceeded max attempts."
                )
                BrevoWebhookEvent.objects.filter(pk=event.pk).update(
                    processing_status=WebhookProcessingStatus.DEAD_LETTER,
                    processed_at=now,
                    next_attempt_at=None,
                    locked_by="",
                    lease_expires_at=None,
                    last_error=reason,
                    updated_at=now,
                )
                logger.warning(
                    "Dead-lettered exhausted BrevoWebhookEvent during claim: event_id=%s attempts=%d",
                    event.pk,
                    event.attempts,
                )
                continue

            claim_token = generate_webhook_claim_token()
            lease_expires_at = now + timedelta(seconds=effective_lease)
            BrevoWebhookEvent.objects.filter(pk=event.pk).update(
                processing_status=WebhookProcessingStatus.PROCESSING,
                attempts=event.attempts + 1,
                locked_by=claim_token,
                lease_expires_at=lease_expires_at,
                updated_at=now,
            )
            return (event.pk, claim_token)

    return None


def _should_update_delivery_status(
    *,
    delivery: NotificationDelivery,
    event_type: str,
    event_at: datetime,
) -> bool:
    """Evaluate explicit event-specific transition rules and out-of-order timestamp protection."""
    if event_type not in EVENT_TO_PROVIDER_STATUS:
        return False

    current_status = delivery.provider_status or ""
    allowed_prev = ALLOWED_PREVIOUS_PROVIDER_STATUSES.get(event_type, frozenset())
    if current_status not in allowed_prev:
        return False

    # Out-of-order protection: never let an older event overwrite a newer confirmed provider status.
    if (
        delivery.provider_event_at is not None
        and event_at < delivery.provider_event_at
        and current_status
        in {
            ProviderDeliveryStatus.DELIVERED,
            ProviderDeliveryStatus.HARD_BOUNCE,
            ProviderDeliveryStatus.INVALID_EMAIL,
            ProviderDeliveryStatus.SPAM,
            ProviderDeliveryStatus.BLOCKED,
            ProviderDeliveryStatus.UNSUBSCRIBED,
        }
    ):
        return False

    return True


def _reconcile_matched_delivery(
    *,
    delivery: NotificationDelivery,
    event: BrevoWebhookEvent,
) -> None:
    """Reconcile a matched NotificationDelivery and enforce suppression policies."""
    previous_status = delivery.provider_status or ""
    event_type = event.event_type
    event_at = event.provider_event_at
    recipient_user = delivery.recipient_user
    recipient_email = recipient_user.email

    if _should_update_delivery_status(
        delivery=delivery,
        event_type=event_type,
        event_at=event_at,
    ):
        new_provider_status = EVENT_TO_PROVIDER_STATUS[event_type]
        update_fields = ["provider_status", "provider_event_at", "updated_at"]
        delivery.provider_status = new_provider_status
        delivery.provider_event_at = (
            max(delivery.provider_event_at, event_at) if delivery.provider_event_at else event_at
        )

        if event_type == WebhookEventType.DELIVERED:
            delivery.delivered_at = event_at
            update_fields.append("delivered_at")
        elif event_type in {
            WebhookEventType.SOFT_BOUNCE,
            WebhookEventType.HARD_BOUNCE,
            WebhookEventType.INVALID_EMAIL,
            WebhookEventType.SPAM,
            WebhookEventType.BLOCKED,
        }:
            delivery.bounced_at = event_at
            update_fields.append("bounced_at")

        delivery.save(update_fields=update_fields)

    # Apply founder-approved email suppression policies using authoritative recipient email.
    if event_type == WebhookEventType.HARD_BOUNCE:
        record_permanent_suppression(
            email=recipient_email,
            reason=SuppressionReason.HARD_BOUNCE,
            user=recipient_user,
            occurred_at=event_at,
        )
    elif event_type == WebhookEventType.INVALID_EMAIL:
        record_permanent_suppression(
            email=recipient_email,
            reason=SuppressionReason.INVALID_EMAIL,
            user=recipient_user,
            occurred_at=event_at,
        )
    elif event_type == WebhookEventType.SPAM:
        record_permanent_suppression(
            email=recipient_email,
            reason=SuppressionReason.SPAM_COMPLAINT,
            user=recipient_user,
            occurred_at=event_at,
        )
    elif event_type == WebhookEventType.SOFT_BOUNCE:
        # Late soft bounce after confirmed delivery must not penalize the recipient mailbox.
        if previous_status != ProviderDeliveryStatus.DELIVERED:
            record_soft_bounce(
                email=recipient_email,
                user=recipient_user,
                occurred_at=event_at,
                provider_event_key=event.provider_event_key,
            )
    elif event_type == WebhookEventType.DELIVERED:
        record_confirmed_delivery(
            email=recipient_email,
            occurred_at=event_at,
        )
    # DEFERRED, BLOCKED, UNSUBSCRIBED, and ERROR intentionally do NOT trigger automatic suppression.


def process_claimed_webhook_event(
    event_id: UUID,
    *,
    expected_claim_token: str,
    max_attempts: int = 5,
) -> str:
    """Reconcile a previously claimed BrevoWebhookEvent with strict UUID4 ownership and lease fencing.

    All ownership validation, delivery correlation, suppression updates, and inbox finalization
    execute inside a single atomic PostgreSQL transaction holding `SELECT ... FOR UPDATE` on
    the webhook row. Invalid/missing tokens or expired leases fail closed with `"LEASE_LOST"`
    and commit zero database side effects.
    """
    if not _is_valid_canonical_uuid4(expected_claim_token):
        return "LEASE_LOST"

    effective_max_attempts = max(1, min(int(max_attempts), 20))

    try:
        with transaction.atomic():
            now = timezone.now()
            event = BrevoWebhookEvent.objects.select_for_update().filter(pk=event_id).first()
            if not _has_valid_active_claim(
                event,
                expected_claim_token=expected_claim_token,
                now=now,
            ):
                return "LEASE_LOST"

            candidates = list(
                NotificationDelivery.objects.select_for_update()
                .select_related("recipient_user")
                .filter(
                    provider_message_id__in=[
                        event.provider_message_id,
                        f"<{event.provider_message_id}>",
                    ]
                )
                .order_by("-created_at")
            )

            if not candidates:
                if event.attempts < WEBHOOK_UNMATCHED_RETRY_LIMIT:
                    event.processing_status = WebhookProcessingStatus.PENDING
                    event.next_attempt_at = now + timedelta(
                        seconds=WEBHOOK_UNMATCHED_RETRY_DELAY_SECONDS
                    )
                    event.locked_by = ""
                    event.lease_expires_at = None
                    event.last_error = "Delivery record not yet found; retrying."
                    event.save(
                        update_fields=[
                            "processing_status",
                            "next_attempt_at",
                            "locked_by",
                            "lease_expires_at",
                            "last_error",
                            "updated_at",
                        ]
                    )
                    return WebhookProcessingStatus.PENDING

                event.processing_status = WebhookProcessingStatus.IGNORED
                event.processed_at = now
                event.next_attempt_at = None
                event.locked_by = ""
                event.lease_expires_at = None
                event.last_error = "Unmatched provider_message_id."
                event.save(
                    update_fields=[
                        "processing_status",
                        "processed_at",
                        "next_attempt_at",
                        "locked_by",
                        "lease_expires_at",
                        "last_error",
                        "updated_at",
                    ]
                )
                return WebhookProcessingStatus.IGNORED

            matched_delivery: NotificationDelivery | None = None
            for candidate in candidates:
                if hash_email_address(candidate.recipient_user.email) == event.recipient_email_hash:
                    matched_delivery = candidate
                    break

            if matched_delivery is None:
                logger.warning(
                    "Ignoring Brevo webhook event due to recipient email hash mismatch: event_id=%s",
                    event.id,
                )
                event.processing_status = WebhookProcessingStatus.IGNORED
                event.processed_at = now
                event.next_attempt_at = None
                event.locked_by = ""
                event.lease_expires_at = None
                event.last_error = "Recipient email hash mismatch."
                event.save(
                    update_fields=[
                        "processing_status",
                        "processed_at",
                        "next_attempt_at",
                        "locked_by",
                        "lease_expires_at",
                        "last_error",
                        "updated_at",
                    ]
                )
                return WebhookProcessingStatus.IGNORED

            _reconcile_matched_delivery(delivery=matched_delivery, event=event)
            event.delivery = matched_delivery
            event.processing_status = WebhookProcessingStatus.PROCESSED
            event.processed_at = now
            event.next_attempt_at = None
            event.locked_by = ""
            event.lease_expires_at = None
            event.last_error = ""
            event.save(
                update_fields=[
                    "delivery",
                    "processing_status",
                    "processed_at",
                    "next_attempt_at",
                    "locked_by",
                    "lease_expires_at",
                    "last_error",
                    "updated_at",
                ]
            )
            return WebhookProcessingStatus.PROCESSED
    except Exception as exc:
        logger.error(
            "Error reconciling BrevoWebhookEvent %s (%s)",
            event_id,
            type(exc).__name__,
        )
        # Never persist arbitrary str(exc) to avoid leaking recipient PII, tokens, or payloads.
        sanitized_error = f"Reconciliation error ({type(exc).__name__})"[:255]
        with transaction.atomic():
            now = timezone.now()
            event = BrevoWebhookEvent.objects.select_for_update().filter(pk=event_id).first()
            if not _has_valid_active_claim(
                event,
                expected_claim_token=expected_claim_token,
                now=now,
            ):
                return "LEASE_LOST"

            event.locked_by = ""
            event.lease_expires_at = None
            if event.attempts >= effective_max_attempts:
                event.processing_status = WebhookProcessingStatus.DEAD_LETTER
                event.processed_at = now
                event.next_attempt_at = None
                event.last_error = sanitized_error
                event.save(
                    update_fields=[
                        "processing_status",
                        "processed_at",
                        "next_attempt_at",
                        "locked_by",
                        "lease_expires_at",
                        "last_error",
                        "updated_at",
                    ]
                )
                return WebhookProcessingStatus.DEAD_LETTER

            event.processing_status = WebhookProcessingStatus.PENDING
            event.next_attempt_at = compute_webhook_next_attempt_at(
                attempt_number=event.attempts,
                now=now,
            )
            event.last_error = sanitized_error
            event.save(
                update_fields=[
                    "processing_status",
                    "next_attempt_at",
                    "locked_by",
                    "lease_expires_at",
                    "last_error",
                    "updated_at",
                ]
            )
            return WebhookProcessingStatus.PENDING


def drain_brevo_webhook_inbox(
    *,
    batch_size: int = 50,
    lease_seconds: int | None = None,
    max_attempts: int | None = None,
    time_budget_seconds: float | None = None,
) -> dict[str, int]:
    """Claim and process a bounded batch of due or abandoned Brevo webhook events."""
    effective_lease = lease_seconds or int(getattr(settings, "BREVO_WEBHOOK_LEASE_SECONDS", 180))
    effective_max_attempts = max_attempts or int(getattr(settings, "BREVO_WEBHOOK_MAX_ATTEMPTS", 5))
    effective_budget = (
        time_budget_seconds
        if time_budget_seconds is not None
        else float(getattr(settings, "BREVO_WEBHOOK_DRAIN_TIME_BUDGET_SECONDS", 60))
    )

    counts = {
        "claimed": 0,
        "processed": 0,
        "ignored": 0,
        "retried": 0,
        "dead_lettered": 0,
        "lease_lost": 0,
    }
    deadline = time.monotonic() + max(1.0, effective_budget)

    for _ in range(max(1, batch_size)):
        if time.monotonic() >= deadline:
            break
        claimed = claim_next_webhook_event(
            lease_seconds=effective_lease,
            max_attempts=effective_max_attempts,
        )
        if claimed is None:
            break
        event_id, claim_token = claimed
        counts["claimed"] += 1
        outcome = process_claimed_webhook_event(
            event_id,
            expected_claim_token=claim_token,
            max_attempts=effective_max_attempts,
        )
        if outcome == WebhookProcessingStatus.PROCESSED:
            counts["processed"] += 1
        elif outcome == WebhookProcessingStatus.IGNORED:
            counts["ignored"] += 1
        elif outcome == WebhookProcessingStatus.PENDING:
            counts["retried"] += 1
        elif outcome == WebhookProcessingStatus.DEAD_LETTER:
            counts["dead_lettered"] += 1
        elif outcome == "LEASE_LOST":
            counts["lease_lost"] += 1

    return counts


def purge_old_brevo_webhook_events(
    *,
    retention_days: int | None = None,
    batch_size: int = 500,
) -> int:
    """Purge PROCESSED and IGNORED BrevoWebhookEvent rows older than retention_days in bounded batches.

    NEVER deletes PENDING, PROCESSING, DEAD_LETTER webhook rows, EmailSuppression,
    SoftBounceEvent, or EmailSuppressionClearanceAudit records.
    """
    effective_days = (
        retention_days
        if retention_days is not None
        else int(getattr(settings, "BREVO_WEBHOOK_RETENTION_DAYS", 90))
    )
    cutoff = timezone.now() - timedelta(days=max(1, effective_days))
    capped_batch = max(1, min(batch_size, 5000))

    with transaction.atomic():
        stale_ids = list(
            BrevoWebhookEvent.objects.filter(
                processing_status__in=[
                    WebhookProcessingStatus.PROCESSED,
                    WebhookProcessingStatus.IGNORED,
                ],
                processed_at__isnull=False,
                processed_at__lt=cutoff,
            )
            .order_by("processed_at")
            .values_list("pk", flat=True)[:capped_batch]
        )
        if not stale_ids:
            return 0
        deleted_count, _ = BrevoWebhookEvent.objects.filter(pk__in=stale_ids).delete()
        return deleted_count

