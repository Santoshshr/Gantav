"""DRF rate throttling for notification preferences and Brevo webhook endpoints."""
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


class NotificationPreferencesReadThrottle(UserRateThrottle):
    """60 requests/minute per authenticated user for GET /api/v1/notifications/preferences/."""

    scope = "notification_preferences_read"


class NotificationPreferencesWriteThrottle(UserRateThrottle):
    """20 requests/hour per authenticated user for PATCH /api/v1/notifications/preferences/."""

    scope = "notification_preferences_write"


class BrevoWebhookThrottle(AnonRateThrottle):
    """IP-scoped rate limit (default 300/min) for POST /api/v1/webhooks/brevo/."""

    scope = "brevo_webhook"

