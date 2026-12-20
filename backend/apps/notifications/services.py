"""Server-side transactional email abstraction (Brevo v3 API + local dev backend)."""
from __future__ import annotations

import json
import logging
import socket
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
from email.utils import parsedate_to_datetime
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlencode

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils.html import escape

logger = logging.getLogger(__name__)

BREVO_SMTP_ENDPOINT = "https://api.brevo.com/v3/smtp/email"
MIN_RETRY_AFTER_SECONDS = 5
MAX_RETRY_AFTER_SECONDS = 3600


@dataclass(frozen=True)
class EmailSendResult:
    """Typed result returned after an email backend accepts a message."""

    provider_message_id: str
    backend: str


class EmailDeliveryError(Exception):
    """Base exception raised when transactional email delivery fails."""

    def __init__(self, message: str, *, error_code: str = "EMAIL_DELIVERY_ERROR") -> None:
        super().__init__(message)
        self.error_code = error_code


class RetryableEmailError(EmailDeliveryError):
    """Transient provider or network failure safe to retry with backoff."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "EMAIL_RETRYABLE_ERROR",
        retry_after_seconds: int | None = None,
        uncertain: bool = False,
    ) -> None:
        super().__init__(message, error_code=error_code)
        self.retry_after_seconds = retry_after_seconds
        self.uncertain = uncertain


class PermanentEmailError(EmailDeliveryError):
    """Non-retryable message-level provider or recipient error."""


class EmailSuppressedError(PermanentEmailError):
    """Raised when the recipient email address has an active deliverability suppression."""

    def __init__(self, *, suppression_reason: str) -> None:
        code = f"SUPPRESSED_{suppression_reason or 'ACTIVE'}"[:64]
        super().__init__(
            f"Recipient email address is actively suppressed ({suppression_reason or 'ACTIVE'}).",
            error_code=code,
        )
        self.suppression_reason = suppression_reason or "ACTIVE"


class EmailConfigurationError(RetryableEmailError):
    """Account/credential misconfiguration (401/403/missing key).

    Retryable with bounded backoff (default 5 minutes) so temporary credential
    rotation or misconfiguration pauses delivery without dead-lettering queued events.
    Never silently downgrades production Brevo delivery to console/SMTP.
    """

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "BREVO_CONFIG_ERROR",
        retry_after_seconds: int = 300,
    ) -> None:
        super().__init__(
            message,
            error_code=error_code,
            retry_after_seconds=retry_after_seconds,
            uncertain=False,
        )


def _parse_retry_after(
    raw_header: str | None,
    *,
    now: datetime | None = None,
) -> int | None:
    """Parse RFC 9110 Retry-After header (delta-seconds or HTTP-date), bounded safely."""
    if not raw_header:
        return None
    cleaned = raw_header.strip()
    if not cleaned:
        return None

    # 1. Delta-seconds (reject negative numbers cleanly)
    if cleaned.isdigit():
        seconds = int(cleaned)
        return max(MIN_RETRY_AFTER_SECONDS, min(seconds, MAX_RETRY_AFTER_SECONDS))

    # 2. HTTP-date (e.g., "Wed, 21 Oct 2026 07:28:00 GMT")
    try:
        parsed_dt = parsedate_to_datetime(cleaned)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed_dt is None:
        return None
    if parsed_dt.tzinfo is None:
        parsed_dt = parsed_dt.replace(tzinfo=dt_timezone.utc)
    reference_now = now if now is not None else datetime.now(dt_timezone.utc)
    if reference_now.tzinfo is None:
        reference_now = reference_now.replace(tzinfo=dt_timezone.utc)
    delta_seconds = int((parsed_dt - reference_now).total_seconds())
    return max(MIN_RETRY_AFTER_SECONDS, min(delta_seconds, MAX_RETRY_AFTER_SECONDS))


def _send_via_brevo(
    *,
    recipient_email: str,
    recipient_name: str,
    subject: str,
    html_content: str,
    text_content: str,
    delivery_id: str = "",
    tags: list[str] | None = None,
) -> EmailSendResult:
    api_key = getattr(settings, "BREVO_API_KEY", "").strip()
    if not api_key:
        logger.error("Brevo delivery misconfigured: BREVO_API_KEY is missing.")
        raise EmailConfigurationError(
            "BREVO_API_KEY is not configured.",
            error_code="BREVO_CONFIG_MISSING",
        )

    payload: dict[str, object] = {
        "sender": {
            "name": settings.BREVO_SENDER_NAME,
            "email": settings.BREVO_SENDER_EMAIL,
        },
        "to": [{"email": recipient_email, "name": recipient_name or recipient_email}],
        "subject": subject,
        "htmlContent": html_content,
        "textContent": text_content,
    }
    if delivery_id:
        payload["headers"] = {"X-Gantav-Delivery-ID": delivery_id}
    if tags:
        payload["tags"] = tags[:5]

    timeout = max(1, int(getattr(settings, "BREVO_TIMEOUT_SECONDS", 10)))
    data = json.dumps(payload).encode("utf-8")
    req = urllib_request.Request(
        BREVO_SMTP_ENDPOINT,
        data=data,
        method="POST",
        headers={
            "accept": "application/json",
            "content-type": "application/json",
            "api-key": api_key,
        },
    )

    try:
        with urllib_request.urlopen(req, timeout=timeout) as response:
            status_code = getattr(response, "status", 200)
            raw_body = response.read().decode("utf-8", errors="replace")
            if status_code >= 400:
                raise RetryableEmailError(
                    f"Brevo returned unexpected HTTP {status_code}.",
                    error_code=f"BREVO_HTTP_{status_code}",
                )
            message_id = ""
            if raw_body:
                try:
                    parsed = json.loads(raw_body)
                    if isinstance(parsed, dict) and parsed.get("messageId"):
                        message_id = str(parsed["messageId"])[:128]
                except ValueError:
                    message_id = ""
            return EmailSendResult(provider_message_id=message_id, backend="brevo")
    except urllib_error.HTTPError as exc:
        status_code = exc.code
        retry_after = _parse_retry_after(exc.headers.get("Retry-After") if exc.headers else None)
        if status_code == 429:
            logger.warning("Brevo rate limited transactional dispatch (HTTP 429).")
            raise RetryableEmailError(
                "Brevo rate limited request (HTTP 429).",
                error_code="BREVO_RATE_LIMITED",
                retry_after_seconds=retry_after,
            ) from exc
        if status_code >= 500:
            logger.warning("Brevo transient server error (HTTP %d).", status_code)
            raise RetryableEmailError(
                f"Brevo server error (HTTP {status_code}).",
                error_code=f"BREVO_HTTP_{status_code}",
                retry_after_seconds=retry_after,
            ) from exc
        if status_code in (401, 403):
            logger.error("Brevo authentication/authorization failed (HTTP %d).", status_code)
            raise EmailConfigurationError(
                f"Brevo authentication failed (HTTP {status_code}).",
                error_code=f"BREVO_AUTH_{status_code}",
            ) from exc
        logger.warning("Brevo permanent client error (HTTP %d).", status_code)
        raise PermanentEmailError(
            f"Brevo rejected request (HTTP {status_code}).",
            error_code=f"BREVO_HTTP_{status_code}",
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        logger.warning("Brevo request timed out; delivery outcome is uncertain.")
        raise RetryableEmailError(
            "Brevo request timed out (delivery outcome uncertain).",
            error_code="BREVO_TIMEOUT_UNCERTAIN",
            uncertain=True,
        ) from exc
    except urllib_error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            logger.warning("Brevo socket timed out; delivery outcome is uncertain.")
            raise RetryableEmailError(
                "Brevo request timed out (delivery outcome uncertain).",
                error_code="BREVO_TIMEOUT_UNCERTAIN",
                uncertain=True,
            ) from exc
        logger.warning("Brevo network error: %s", exc.__class__.__name__)
        raise RetryableEmailError(
            "Network error while contacting Brevo.",
            error_code="BREVO_NETWORK_ERROR",
        ) from exc


def send_transactional_email(
    *,
    recipient_email: str,
    recipient_name: str,
    subject: str,
    html_content: str,
    text_content: str,
    delivery_id: str = "",
    tags: list[str] | None = None,
) -> EmailSendResult:
    """Dispatch transactional email via Brevo in production or Django email backend locally.

    Enforces active EmailSuppression centrally for EVERY transactional email category
    (including verification, password reset, interviews, and offers) with no bypass flag.
    Fails closed if suppression lookup fails. Never silently falls back from Brevo to console/SMTP.
    """
    from apps.notifications.suppression import get_active_suppression

    active_suppression = get_active_suppression(recipient_email)
    if active_suppression is not None:
        logger.warning(
            "Blocked transactional email due to active suppression: suppression_id=%s reason=%s",
            active_suppression.id,
            active_suppression.reason,
        )
        raise EmailSuppressedError(suppression_reason=active_suppression.reason)

    backend = getattr(settings, "EMAIL_DELIVERY_BACKEND", "console").strip().lower()
    if backend == "brevo":
        return _send_via_brevo(
            recipient_email=recipient_email,
            recipient_name=recipient_name,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
            delivery_id=delivery_id,
            tags=tags,
        )

    sender = f"{settings.BREVO_SENDER_NAME} <{settings.BREVO_SENDER_EMAIL}>"
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=sender,
        to=[recipient_email],
    )
    message.attach_alternative(html_content, "text/html")
    message.send(fail_silently=False)
    local_id = f"local:{delivery_id}" if delivery_id else "local"
    return EmailSendResult(provider_message_id=local_id[:128], backend=backend)


def send_verification_email(*, recipient_email: str, recipient_name: str, raw_token: str) -> None:
    """Send an email verification link with a single-use expiring token."""
    query = urlencode({"token": raw_token})
    verify_url = f"{settings.FRONTEND_URL}/verify-email?{query}"
    safe_name = escape(recipient_name or "there")
    safe_url = escape(verify_url)

    subject = "Verify your GANTAV email address"
    text_content = (
        f"Hello {recipient_name or 'there'},\n\n"
        "Welcome to GANTAV. Please verify your email address using the link below:\n"
        f"{verify_url}\n\n"
        "This link expires in 24 hours and can only be used once.\n"
        "If you did not create a GANTAV account, you can safely ignore this email."
    )
    html_content = (
        f"<p>Hello {safe_name},</p>"
        "<p>Welcome to GANTAV. Please verify your email address by clicking the link below:</p>"
        f'<p><a href="{safe_url}">Verify Email Address</a></p>'
        "<p>This link expires in 24 hours and can only be used once.</p>"
        "<p>If you did not create a GANTAV account, you can safely ignore this email.</p>"
    )
    send_transactional_email(
        recipient_email=recipient_email,
        recipient_name=recipient_name,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
    )


def send_password_reset_email(*, recipient_email: str, recipient_name: str, raw_token: str) -> None:
    """Send a password reset link with a single-use expiring token."""
    query = urlencode({"token": raw_token})
    reset_url = f"{settings.FRONTEND_URL}/reset-password?{query}"
    safe_name = escape(recipient_name or "there")
    safe_url = escape(reset_url)

    subject = "Reset your GANTAV password"
    text_content = (
        f"Hello {recipient_name or 'there'},\n\n"
        "We received a request to reset your GANTAV password. Use the link below to set a new password:\n"
        f"{reset_url}\n\n"
        "This link expires in 30 minutes and can only be used once.\n"
        "If you did not request a password reset, please ignore this email."
    )
    html_content = (
        f"<p>Hello {safe_name},</p>"
        "<p>We received a request to reset your GANTAV password. Use the link below to set a new password:</p>"
        f'<p><a href="{safe_url}">Reset Password</a></p>'
        "<p>This link expires in 30 minutes and can only be used once.</p>"
        "<p>If you did not request a password reset, please ignore this email.</p>"
    )
    send_transactional_email(
        recipient_email=recipient_email,
        recipient_name=recipient_name,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
    )



def send_email_change_verification_email(
    *,
    recipient_email: str,
    recipient_name: str,
    raw_token: str,
) -> None:
    """Send a single-use 30-minute verification link to a proposed alternate email address."""
    query = urlencode({"token": raw_token})
    verify_url = f"{settings.FRONTEND_URL}/verify-email-change?{query}"
    safe_name = escape(recipient_name or "there")
    safe_url = escape(verify_url)

    subject = "Confirm your new GANTAV email address"
    text_content = (
        f"Hello {recipient_name or 'there'},\n\n"
        "We received a request to make this your new primary GANTAV email address. "
        "Please confirm ownership using the link below:\n"
        f"{verify_url}\n\n"
        "This link expires in 30 minutes and can only be used once.\n"
        "If you did not request this change, you can safely ignore this email."
    )
    html_content = (
        f"<p>Hello {safe_name},</p>"
        "<p>We received a request to make this your new primary GANTAV email address. "
        "Please confirm ownership by clicking the link below:</p>"
        f'<p><a href="{safe_url}">Confirm New Email Address</a></p>'
        "<p>This link expires in 30 minutes and can only be used once.</p>"
        "<p>If you did not request this change, you can safely ignore this email.</p>"
    )
    send_transactional_email(
        recipient_email=recipient_email,
        recipient_name=recipient_name,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
        tags=["email_change_verification"],
    )


def send_email_change_security_notification(
    *,
    recipient_email: str,
    recipient_name: str,
) -> None:
    """Notify a non-suppressed previous email address that the account email changed.

    Never reveals the new email address and never bypasses centralized suppression.
    """
    safe_name = escape(recipient_name or "there")
    subject = "Your GANTAV primary email address was changed"
    text_content = (
        f"Hello {recipient_name or 'there'},\n\n"
        "Your GANTAV account's primary email address was recently updated. "
        "This email address can no longer be used to sign in to your account.\n\n"
        "If you did not authorize this change, please contact GANTAV support immediately."
    )
    html_content = (
        f"<p>Hello {safe_name},</p>"
        "<p>Your GANTAV account's primary email address was recently updated. "
        "This email address can no longer be used to sign in to your account.</p>"
        "<p>If you did not authorize this change, please contact GANTAV support immediately.</p>"
    )
    send_transactional_email(
        recipient_email=recipient_email,
        recipient_name=recipient_name,
        subject=subject,
        html_content=html_content,
        text_content=text_content,
        tags=["email_change_security_notice"],
    )
