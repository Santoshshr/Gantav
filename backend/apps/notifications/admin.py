"""Read-only operational Django Admin for notification deliveries, webhooks, preferences, and suppressions."""
from django.contrib import admin

from apps.notifications.models import (
    BrevoWebhookEvent,
    EmailSuppression,
    EmailSuppressionClearanceAudit,
    NotificationDelivery,
    NotificationPreference,
)


@admin.register(NotificationDelivery)
class NotificationDeliveryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "outbox_event_id",
        "recipient_user_id",
        "channel",
        "template_key",
        "status",
        "provider_status",
        "attempts",
        "provider_message_id",
        "error_code",
        "sent_at",
        "delivered_at",
        "created_at",
    )
    list_filter = ("channel", "status", "provider_status", "error_code", "template_key")
    search_fields = ("id", "outbox_event__id", "provider_message_id", "error_code")
    readonly_fields = (
        "id",
        "outbox_event",
        "recipient_user_id",
        "channel",
        "template_key",
        "status",
        "provider_status",
        "provider_event_at",
        "delivered_at",
        "bounced_at",
        "attempts",
        "provider_message_id",
        "error_code",
        "last_error",
        "sent_at",
        "created_at",
        "updated_at",
    )
    exclude = ("recipient_user",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user_id",
        "email_new_applications",
        "email_application_updates",
        "updated_at",
    )
    list_filter = ("email_new_applications", "email_application_updates")
    readonly_fields = ("id", "user", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BrevoWebhookEvent)
class BrevoWebhookEventAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "event_type",
        "processing_status",
        "provider_message_id",
        "attempts",
        "provider_event_at",
        "processed_at",
        "created_at",
    )
    list_filter = ("event_type", "processing_status")
    search_fields = ("id", "provider_message_id", "provider_event_key", "reason_code")
    readonly_fields = (
        "id",
        "provider_event_key",
        "provider_message_id",
        "event_type",
        "recipient_email_hash",
        "provider_event_at",
        "reason_code",
        "delivery",
        "processing_status",
        "attempts",
        "next_attempt_at",
        "lease_expires_at",
        "processed_at",
        "last_error",
        "created_at",
        "updated_at",
    )
    exclude = ("locked_by",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EmailSuppression)
class EmailSuppressionAdmin(admin.ModelAdmin):
    """Superadmin-restricted read-only view for email suppressions (clearance via audited service only)."""

    list_display = (
        "id",
        "is_active",
        "reason",
        "soft_bounce_count",
        "suppressed_at",
        "review_after",
        "cleared_at",
        "updated_at",
    )
    list_filter = ("is_active", "reason")
    search_fields = ("id", "reason")
    readonly_fields = (
        "id",
        "email",
        "user",
        "reason",
        "is_active",
        "soft_bounce_count",
        "first_soft_bounce_at",
        "last_soft_bounce_at",
        "suppressed_at",
        "review_after",
        "cleared_at",
        "cleared_by",
        "clearance_reason",
        "created_at",
        "updated_at",
    )

    def has_module_permission(self, request):
        return bool(request.user and request.user.is_superuser)

    def has_view_permission(self, request, obj=None):
        return bool(request.user and request.user.is_superuser)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EmailSuppressionClearanceAudit)
class EmailSuppressionClearanceAuditAdmin(admin.ModelAdmin):
    """Append-only superadmin audit log of historical email suppression clearances."""

    list_display = (
        "id",
        "suppression_id",
        "previous_reason",
        "previous_is_active",
        "cleared_by_id",
        "cleared_at",
    )
    list_filter = ("previous_reason", "previous_is_active")
    search_fields = ("id", "suppression__id", "clearance_reason")
    readonly_fields = (
        "id",
        "suppression",
        "previous_reason",
        "previous_is_active",
        "cleared_by",
        "clearance_reason",
        "cleared_at",
        "created_at",
        "updated_at",
    )

    def has_module_permission(self, request):
        return bool(request.user and request.user.is_superuser)

    def has_view_permission(self, request, obj=None):
        return bool(request.user and request.user.is_superuser)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
