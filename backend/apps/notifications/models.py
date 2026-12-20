"""Database models for notification deliveries, preferences, Brevo webhook inbox, and email suppression."""
from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TimeStampedUUIDModel


def normalize_email_address(raw_email: str) -> str:
    """Normalize an email address consistently (trimmed, lowercase) for suppression/hashing."""
    return (raw_email or "").strip().lower()


class NotificationChannel(models.TextChoices):
    EMAIL = "EMAIL", "Email"


class NotificationDeliveryStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    SENT = "SENT", "Sent"
    FAILED = "FAILED", "Failed"
    SKIPPED = "SKIPPED", "Skipped"
    SUPPRESSED = "SUPPRESSED", "Suppressed"


class ProviderDeliveryStatus(models.TextChoices):
    ACCEPTED = "ACCEPTED", "Accepted"
    DELIVERED = "DELIVERED", "Delivered"
    DEFERRED = "DEFERRED", "Deferred"
    SOFT_BOUNCE = "SOFT_BOUNCE", "Soft Bounce"
    HARD_BOUNCE = "HARD_BOUNCE", "Hard Bounce"
    INVALID_EMAIL = "INVALID_EMAIL", "Invalid Email"
    BLOCKED = "BLOCKED", "Blocked"
    SPAM = "SPAM", "Spam Complaint"
    UNSUBSCRIBED = "UNSUBSCRIBED", "Unsubscribed"


class WebhookEventType(models.TextChoices):
    DELIVERED = "DELIVERED", "Delivered"
    DEFERRED = "DEFERRED", "Deferred"
    SOFT_BOUNCE = "SOFT_BOUNCE", "Soft Bounce"
    HARD_BOUNCE = "HARD_BOUNCE", "Hard Bounce"
    INVALID_EMAIL = "INVALID_EMAIL", "Invalid Email"
    BLOCKED = "BLOCKED", "Blocked"
    SPAM = "SPAM", "Spam Complaint"
    UNSUBSCRIBED = "UNSUBSCRIBED", "Unsubscribed"
    ERROR = "ERROR", "Error"


class WebhookProcessingStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    PROCESSING = "PROCESSING", "Processing"
    PROCESSED = "PROCESSED", "Processed"
    IGNORED = "IGNORED", "Ignored"
    DEAD_LETTER = "DEAD_LETTER", "Dead Letter"


class SuppressionReason(models.TextChoices):
    HARD_BOUNCE = "HARD_BOUNCE", "Hard Bounce"
    INVALID_EMAIL = "INVALID_EMAIL", "Invalid Email"
    SPAM_COMPLAINT = "SPAM_COMPLAINT", "Spam Complaint"
    BLOCKED_REVIEW = "BLOCKED_REVIEW", "Blocked (Review Required)"
    REPEATED_SOFT_BOUNCE = "REPEATED_SOFT_BOUNCE", "Repeated Soft Bounce"


class NotificationDelivery(TimeStampedUUIDModel):
    """Per-recipient idempotent delivery log linked to an ApplicationOutboxEvent.

    Distinguishes application-level delivery status (`SENT` = provider accepted, `SUPPRESSED` =
    blocked by active address suppression, `SKIPPED` = preference opt-out) from provider-level
    reconciliation status (`DELIVERED`, `HARD_BOUNCE`, `SPAM`, etc.).
    Never stores rendered email bodies, CV attachments, signed URLs, or candidate PII.
    """

    outbox_event = models.ForeignKey(
        "applications.ApplicationOutboxEvent",
        on_delete=models.PROTECT,
        related_name="deliveries",
    )
    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="notification_deliveries",
    )
    channel = models.CharField(
        max_length=16,
        choices=NotificationChannel.choices,
        default=NotificationChannel.EMAIL,
    )
    template_key = models.CharField(max_length=64, blank=True)
    status = models.CharField(
        max_length=16,
        choices=NotificationDeliveryStatus.choices,
        default=NotificationDeliveryStatus.PENDING,
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    provider_message_id = models.CharField(max_length=128, blank=True, db_index=True)
    provider_status = models.CharField(
        max_length=24,
        choices=ProviderDeliveryStatus.choices,
        blank=True,
        db_index=True,
    )
    provider_event_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    bounced_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    last_error = models.CharField(max_length=255, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notifications_delivery"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["outbox_event", "recipient_user", "channel"],
                name="notif_delivery_unique_event_recipient_channel",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="notif_deliv_status_created_idx"),
            models.Index(fields=["outbox_event", "status"], name="notif_deliv_event_status_idx"),
            models.Index(
                fields=["provider_status", "-created_at"],
                name="notif_deliv_prov_status_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"NotificationDelivery<{self.id}> ({self.channel}:{self.status})"


class NotificationPreference(TimeStampedUUIDModel):
    """User-level notification preferences (optional operational categories only).

    Mandatory transactional categories (submission receipts, interviews, formal offers,
    account security) cannot be disabled by these preferences.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notification_preference",
    )
    email_new_applications = models.BooleanField(default=True)
    email_application_updates = models.BooleanField(default=True)

    class Meta:
        db_table = "notifications_preference"

    def __str__(self) -> str:
        return f"NotificationPreference<user={self.user_id}>"


class BrevoWebhookEvent(TimeStampedUUIDModel):
    """Durable, privacy-minimized PostgreSQL inbox for Brevo transactional webhooks.

    Never stores raw JSON payloads, Authorization headers, raw recipient emails,
    subjects, message bodies, or mirror links.
    """

    provider_event_key = models.CharField(max_length=64, unique=True)
    provider_message_id = models.CharField(max_length=128, db_index=True)
    event_type = models.CharField(
        max_length=32,
        choices=WebhookEventType.choices,
        db_index=True,
    )
    recipient_email_hash = models.CharField(max_length=64, db_index=True)
    provider_event_at = models.DateTimeField(db_index=True)
    reason_code = models.CharField(max_length=128, blank=True)
    delivery = models.ForeignKey(
        NotificationDelivery,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="webhook_events",
    )
    processing_status = models.CharField(
        max_length=16,
        choices=WebhookProcessingStatus.choices,
        default=WebhookProcessingStatus.PENDING,
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    locked_by = models.CharField(max_length=64, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "notifications_brevo_webhook_event"
        ordering = ["created_at"]
        indexes = [
            models.Index(
                fields=["processing_status", "next_attempt_at", "created_at"],
                name="notif_wh_due_idx",
            ),
            models.Index(
                fields=["processing_status", "lease_expires_at"],
                name="notif_wh_lease_idx",
            ),
            models.Index(
                fields=["processing_status", "processed_at"],
                name="notif_wh_cleanup_idx",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not (self.provider_event_key or "").strip():
            raise ValidationError({"provider_event_key": "provider_event_key is required."})
        if not (self.provider_message_id or "").strip():
            raise ValidationError({"provider_message_id": "provider_message_id is required."})
        if not (self.recipient_email_hash or "").strip():
            raise ValidationError({"recipient_email_hash": "recipient_email_hash is required."})

    def __str__(self) -> str:
        return f"BrevoWebhookEvent<{self.event_type}> ({self.processing_status})"


class EmailSuppression(TimeStampedUUIDModel):
    """Normalized email-address deliverability suppression state.

    Active suppressions block ALL transactional emails (including mandatory categories)
    prior to Brevo submission. Never hard-deleted during normal operations.
    """

    email = models.EmailField(max_length=254, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="email_suppressions",
    )
    reason = models.CharField(
        max_length=32,
        choices=SuppressionReason.choices,
        blank=True,
    )
    is_active = models.BooleanField(default=False, db_index=True)
    soft_bounce_count = models.PositiveSmallIntegerField(default=0)
    first_soft_bounce_at = models.DateTimeField(null=True, blank=True)
    last_soft_bounce_at = models.DateTimeField(null=True, blank=True)
    suppressed_at = models.DateTimeField(null=True, blank=True)
    review_after = models.DateTimeField(null=True, blank=True)
    cleared_at = models.DateTimeField(null=True, blank=True)
    cleared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    clearance_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "notifications_email_suppression"
        ordering = ["-updated_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")),
                name="notif_supp_email_lowercase_chk",
            ),
            models.CheckConstraint(
                condition=~models.Q(email=""),
                name="notif_supp_email_nonempty_chk",
            ),
        ]
        indexes = [
            models.Index(fields=["is_active", "reason"], name="notif_supp_active_reason_idx"),
        ]

    def save(self, *args, **kwargs):
        self.email = normalize_email_address(self.email)
        if not self.email:
            raise ValidationError("Email address is required for EmailSuppression.")
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        state = "ACTIVE" if self.is_active else "INACTIVE"
        return f"EmailSuppression<{self.id}> ({state}:{self.reason or 'TRACKING'})"


class SoftBounceEvent(TimeStampedUUIDModel):
    """Durable soft-bounce event history supporting a true rolling 7-day suppression window."""

    suppression = models.ForeignKey(
        EmailSuppression,
        on_delete=models.CASCADE,
        related_name="soft_bounce_events",
    )
    provider_event_key = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
    )
    occurred_at = models.DateTimeField(db_index=True)
    reset_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notifications_soft_bounce_event"
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(
                fields=["suppression", "reset_at", "occurred_at"],
                name="notif_sb_supp_reset_occ_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"SoftBounceEvent<{self.id}> ({self.occurred_at.isoformat()})"


class EmailSuppressionClearanceAudit(TimeStampedUUIDModel):
    """Append-only audit record for every superadmin email suppression clearance."""

    suppression = models.ForeignKey(
        EmailSuppression,
        on_delete=models.PROTECT,
        related_name="clearance_audits",
    )
    previous_reason = models.CharField(max_length=32, blank=True)
    previous_is_active = models.BooleanField(default=True)
    cleared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
    )
    clearance_reason = models.CharField(max_length=255)
    cleared_at = models.DateTimeField()

    class Meta:
        db_table = "notifications_email_suppression_clearance_audit"
        ordering = ["-cleared_at"]
        indexes = [
            models.Index(
                fields=["suppression", "-cleared_at"],
                name="notif_supp_clr_aud_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("EmailSuppressionClearanceAudit records are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("EmailSuppressionClearanceAudit records cannot be deleted.")

    def __str__(self) -> str:
        return f"EmailSuppressionClearanceAudit<{self.id}> (suppression={self.suppression_id})"
