"""Confidential outbox email delivery for employer team invitations."""
from __future__ import annotations

import logging

from django.conf import settings
from django.utils import timezone

from apps.applications.constants import OutboxEventStatus, OutboxEventType
from apps.applications.models import ApplicationOutboxEvent
from apps.employers.token_crypto import decrypt_token_from_outbox
from apps.notifications.services import send_transactional_email
from apps.notifications.suppression import get_active_suppression

logger = logging.getLogger(__name__)


def _scrub_encrypted_token(event: ApplicationOutboxEvent) -> None:
    """Remove encrypted token ciphertext from durable outbox payload after delivery."""
    if isinstance(event.payload, dict) and "encrypted_token" in event.payload:
        new_payload = dict(event.payload)
        new_payload.pop("encrypted_token", None)
        event.payload = new_payload
        event.save(update_fields=["payload", "updated_at"])


def deliver_employer_invitation_outbox_event(event: ApplicationOutboxEvent) -> bool:
    """Deliver an invitation outbox event and scrub encrypted token material on completion."""
    if event.event_type not in (
        OutboxEventType.EMPLOYER_INVITATION_SENT,
        OutboxEventType.EMPLOYER_INVITATION_RESENT,
        OutboxEventType.EMPLOYER_INVITATION_REVOKED,
    ):
        return False

    org = event.organization
    payload = event.payload if isinstance(event.payload, dict) else {}
    invited_email = str(payload.get("invited_email") or "").strip().lower()
    if not org or not invited_email:
        return False

    if get_active_suppression(invited_email):
        logger.info("Skipping invitation email for suppressed address on event=%s", event.id)
        _scrub_encrypted_token(event)
        event.status = OutboxEventStatus.SENT
        event.processed_at = timezone.now()
        event.save(update_fields=["status", "processed_at", "updated_at"])
        return True

    role = str(payload.get("role") or "RECRUITER")
    frontend_base = getattr(settings, "FRONTEND_URL", "http://localhost:3000").rstrip("/")

    if event.event_type == OutboxEventType.EMPLOYER_INVITATION_REVOKED:
        subject = f"Invitation cancelled: {org.name} on GANTAV"
        text_body = (
            f"Your invitation to join {org.name} on GANTAV as {role} has been cancelled."
        )
        html_body = f"<p>{text_body}</p>"
    else:
        encrypted_token = str(payload.get("encrypted_token") or "")
        if not encrypted_token:
            raise ValueError("Missing encrypted_token in invitation outbox payload.")
        raw_token = decrypt_token_from_outbox(encrypted_token)
        accept_url = f"{frontend_base}/employer/invitations/accept#token={raw_token}"
        subject = f"You're invited to join {org.name} on GANTAV"
        text_body = (
            f"You have been invited to join {org.name} on GANTAV as {role}.\n\n"
            f"Accept your invitation using your verified GANTAV Employer account:\n{accept_url}\n\n"
            "This invitation link expires in 7 days and can only be used once."
        )
        html_body = (
            f"<p>You have been invited to join <strong>{org.name}</strong> on GANTAV as "
            f"<strong>{role}</strong>.</p>"
            f'<p><a href="{accept_url}">Accept Invitation</a></p>'
            "<p>This invitation link expires in 7 days and requires a verified GANTAV Employer account "
            "matching this email address.</p>"
        )

    send_transactional_email(
        to_email=invited_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )
    _scrub_encrypted_token(event)
    event.status = OutboxEventStatus.SENT
    event.processed_at = timezone.now()
    event.save(update_fields=["status", "processed_at", "updated_at"])
    return True
