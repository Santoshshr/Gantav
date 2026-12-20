"""Transactional services for verified alternate-email recovery and suppression preservation."""
from __future__ import annotations

import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import (
    AccountStatus,
    EmailChangeAudit,
    EmailChangeAuditEventType,
    EmailChangeRequest,
    EmailChangeRequestStatus,
    User,
    UserManager,
)
from apps.accounts.services import hash_token, revoke_user_sessions
from apps.notifications.services import (
    EmailDeliveryError,
    EmailSuppressedError,
    send_email_change_security_notification,
    send_email_change_verification_email,
)
from apps.notifications.suppression import get_active_suppression

logger = logging.getLogger(__name__)

EMAIL_CHANGE_TOKEN_TTL_MINUTES = 30
EMAIL_CHANGE_MAX_REQUESTS_PER_HOUR = 3
EMAIL_CHANGE_COOLDOWN_HOURS = 24


class EmailRecoveryError(Exception):
    """Base error for alternate-email recovery operations."""


class EmailRecoveryAuthError(EmailRecoveryError):
    """Raised when password reauthentication fails or the account is unusable."""


class EmailRecoveryValidationError(EmailRecoveryError):
    """Raised when the proposed target email is invalid, unchanged, or actively suppressed."""


class EmailRecoveryRateLimitError(EmailRecoveryError):
    """Raised when the 3/hour request limit or 24-hour post-change cooldown is active."""


class EmailRecoveryTokenError(EmailRecoveryError):
    """Raised when a confirmation token is invalid, expired, replayed, cross-user, or ineligible."""


@dataclass(frozen=True)
class EmailChangeRequestResult:
    """Externally safe result of requesting an alternate-email verification challenge.

    For already-owned addresses (FD-6), `accepted=True` is returned identically to eligible
    requests while `verification_dispatched=False` ensures no usable token or email is issued.
    """

    accepted: bool
    verification_dispatched: bool
    expires_at: datetime | None = None
    request_id: UUID | None = None


@dataclass(frozen=True)
class EmailChangeConfirmResult:
    """Result of atomically confirming an alternate-email change."""

    user: User
    previous_email_masked: str
    new_email_masked: str
    previous_was_suppressed: bool
    revoked_other_sessions: int


def mask_email_for_audit(raw_email: str) -> str:
    """Return a minimal masked representation (e.g. `u***@example.com`) without raw local-part PII."""
    normalized = UserManager.normalize_email(raw_email)
    if not normalized or "@" not in normalized:
        return ""
    local, domain = normalized.split("@", 1)
    if len(local) <= 1:
        masked_local = "*"
    elif len(local) == 2:
        masked_local = f"{local[0]}*"
    else:
        masked_local = f"{local[0]}***{local[-1]}"
    return f"{masked_local}@{domain}"[:128]


def _dispatch_email_change_verification_safe(
    *,
    user_id: UUID,
    target_email: str,
    recipient_name: str,
    raw_token: str,
) -> None:
    """Post-commit dispatch of the alternate-email verification link via centralized service."""
    try:
        send_email_change_verification_email(
            recipient_email=target_email,
            recipient_name=recipient_name,
            raw_token=raw_token,
        )
    except EmailSuppressedError as exc:
        logger.warning(
            "Alternate-email verification suppressed at dispatch: user_id=%s reason=%s",
            user_id,
            exc.suppression_reason,
        )
    except EmailDeliveryError:
        logger.warning("Alternate-email verification delivery failed: user_id=%s", user_id)


def _dispatch_previous_email_security_notice_safe(
    *,
    user: User,
    change_req_id: UUID,
    previous_email: str,
    previous_email_masked: str,
    new_email_masked: str,
    previous_was_suppressed: bool,
) -> None:
    """FD-5: Notify previous email ONLY if not suppressed; never bypass mandatory suppression."""
    if get_active_suppression(previous_email) is not None:
        EmailChangeAudit.objects.create(
            user=user,
            request_id=change_req_id,
            event_type=EmailChangeAuditEventType.SECURITY_NOTIFICATION_SUPPRESSED,
            previous_email_masked=previous_email_masked,
            target_email_masked=new_email_masked,
            previous_was_suppressed=True,
            detail="Previous address is actively suppressed; security notice skipped.",
        )
        return

    try:
        send_email_change_security_notification(
            recipient_email=previous_email,
            recipient_name=user.full_name,
        )
    except EmailSuppressedError:
        EmailChangeAudit.objects.create(
            user=user,
            request_id=change_req_id,
            event_type=EmailChangeAuditEventType.SECURITY_NOTIFICATION_SUPPRESSED,
            previous_email_masked=previous_email_masked,
            target_email_masked=new_email_masked,
            previous_was_suppressed=True,
            detail="Previous address suppressed at dispatch; security notice skipped.",
        )
    except EmailDeliveryError:
        logger.warning("Previous-email security notice delivery failed: user_id=%s", user.pk)
    else:
        EmailChangeAudit.objects.create(
            user=user,
            request_id=change_req_id,
            event_type=EmailChangeAuditEventType.SECURITY_NOTIFICATION_SENT,
            previous_email_masked=previous_email_masked,
            target_email_masked=new_email_masked,
            previous_was_suppressed=previous_was_suppressed,
            detail="Security notification dispatched to non-suppressed previous address.",
        )


def request_alternate_email_change(
    *,
    user: User,
    target_email: str,
    current_password: str,
) -> EmailChangeRequestResult:
    """Validate password, limits, and suppression, then issue a single-use alternate-email token.

    Enforces:
      - FD-3: Mandatory current password confirmation.
      - FD-4: Max 3 requests per rolling hour (including rejected attempts) and 24-hour cooldown
        after a confirmed primary-email change.
      - FD-6: Generic accepted response for already-owned target emails without issuing a token
        or revealing account existence.
      - Centralized suppression check before issuing a verification challenge.
    """
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(pk=user.pk)
        if not locked_user.is_account_usable:
            raise EmailRecoveryAuthError("This account is not eligible for email recovery.")

        if not locked_user.check_password(current_password or ""):
            raise EmailRecoveryAuthError("Current password is incorrect.")

        normalized_target = UserManager.normalize_email(target_email)
        try:
            validate_email(normalized_target)
        except DjangoValidationError as exc:
            raise EmailRecoveryValidationError("Enter a valid email address.") from exc

        if normalized_target == locked_user.email:
            raise EmailRecoveryValidationError(
                "The new email address must be different from your current email address."
            )

        now = timezone.now()

        # FD-4: 24-hour post-change cooldown after any confirmed primary-email change.
        cooldown_cutoff = now - timedelta(hours=EMAIL_CHANGE_COOLDOWN_HOURS)
        if EmailChangeRequest.objects.filter(
            user=locked_user,
            status=EmailChangeRequestStatus.CONFIRMED,
            confirmed_at__gte=cooldown_cutoff,
        ).exists():
            raise EmailRecoveryRateLimitError(
                "You recently changed your email address. Please wait 24 hours before requesting another change."
            )

        # FD-4: Rolling 3 requests per hour (counting rejected attempts so abuse cannot bypass limit).
        rate_window_start = now - timedelta(hours=1)
        recent_attempts = EmailChangeAudit.objects.filter(
            user=locked_user,
            event_type__in=[
                EmailChangeAuditEventType.REQUESTED,
                EmailChangeAuditEventType.REJECTED_SUPPRESSED,
                EmailChangeAuditEventType.REJECTED_TAKEN,
            ],
            created_at__gte=rate_window_start,
        ).count()
        if recent_attempts >= EMAIL_CHANGE_MAX_REQUESTS_PER_HOUR:
            raise EmailRecoveryRateLimitError(
                "Too many email change requests. Please wait before trying again."
            )

        prev_masked = mask_email_for_audit(locked_user.email)
        target_masked = mask_email_for_audit(normalized_target)
        previous_was_suppressed = get_active_suppression(locked_user.email) is not None

        # Reject actively suppressed target addresses (permanent or temporary).
        # Commit the REJECTED_SUPPRESSED audit row so it is preserved and counted toward 3/hour limit.
        rejected_suppressed = get_active_suppression(normalized_target) is not None
        if rejected_suppressed:
            EmailChangeAudit.objects.create(
                user=locked_user,
                event_type=EmailChangeAuditEventType.REJECTED_SUPPRESSED,
                previous_email_masked=prev_masked,
                target_email_masked=target_masked,
                previous_was_suppressed=previous_was_suppressed,
                detail="Proposed alternate email is actively suppressed.",
            )

        if not rejected_suppressed:
            # FD-6: Anti-enumeration for already-owned target addresses.
            if User.objects.filter(email=normalized_target).exists():
                # Perform dummy token generation/hashing to minimize timing side channels.
                _ = hash_token(secrets.token_urlsafe(32))
                EmailChangeAudit.objects.create(
                    user=locked_user,
                    event_type=EmailChangeAuditEventType.REJECTED_TAKEN,
                    previous_email_masked=prev_masked,
                    target_email_masked=target_masked,
                    previous_was_suppressed=previous_was_suppressed,
                    detail="Proposed alternate email is already associated with another account.",
                )
                return EmailChangeRequestResult(
                    accepted=True,
                    verification_dispatched=False,
                    expires_at=None,
                    request_id=None,
                )

            # Invalidate any prior pending request for this user before creating a new one.
            prior_pending = list(
                EmailChangeRequest.objects.select_for_update().filter(
                    user=locked_user,
                    status=EmailChangeRequestStatus.PENDING,
                )
            )
            for prior in prior_pending:
                new_status = (
                    EmailChangeRequestStatus.EXPIRED
                    if now >= prior.expires_at
                    else EmailChangeRequestStatus.CANCELLED
                )
                prior.status = new_status
                prior.used_at = now
                prior.save(update_fields=["status", "used_at", "updated_at"])
                EmailChangeAudit.objects.create(
                    user=locked_user,
                    request=prior,
                    event_type=(
                        EmailChangeAuditEventType.EXPIRED
                        if new_status == EmailChangeRequestStatus.EXPIRED
                        else EmailChangeAuditEventType.CANCELLED
                    ),
                    previous_email_masked=mask_email_for_audit(prior.previous_email),
                    target_email_masked=mask_email_for_audit(prior.target_email),
                    previous_was_suppressed=previous_was_suppressed,
                    detail="Superseded by a newer alternate-email recovery request.",
                )

            raw_token = secrets.token_urlsafe(32)  # 256 bits of entropy
            token_hash = hash_token(raw_token)
            expires_at = now + timedelta(minutes=EMAIL_CHANGE_TOKEN_TTL_MINUTES)

            req = EmailChangeRequest.objects.create(
                user=locked_user,
                previous_email=locked_user.email,
                target_email=normalized_target,
                token_hash=token_hash,
                status=EmailChangeRequestStatus.PENDING,
                expires_at=expires_at,
            )
            EmailChangeAudit.objects.create(
                user=locked_user,
                request=req,
                event_type=EmailChangeAuditEventType.REQUESTED,
                previous_email_masked=prev_masked,
                target_email_masked=target_masked,
                previous_was_suppressed=previous_was_suppressed,
                detail="Alternate-email recovery requested.",
            )
            EmailChangeAudit.objects.create(
                user=locked_user,
                request=req,
                event_type=EmailChangeAuditEventType.VERIFICATION_ISSUED,
                previous_email_masked=prev_masked,
                target_email_masked=target_masked,
                previous_was_suppressed=previous_was_suppressed,
                detail="Single-use 30-minute verification token issued.",
            )

            # Dispatch verification email ONLY after DB commit.
            user_id_copy = locked_user.pk
            recipient_name_copy = locked_user.full_name
            transaction.on_commit(
                lambda: _dispatch_email_change_verification_safe(
                    user_id=user_id_copy,
                    target_email=normalized_target,
                    recipient_name=recipient_name_copy,
                    raw_token=raw_token,
                )
            )

            return EmailChangeRequestResult(
                accepted=True,
                verification_dispatched=True,
                expires_at=expires_at,
                request_id=req.pk,
            )

    raise EmailRecoveryValidationError(
        "This email address cannot receive emails from GANTAV. Please choose a different address."
    )


def confirm_alternate_email_change(
    *,
    user: User,
    raw_token: str,
    current_session_key: str | None = None,
) -> EmailChangeConfirmResult:
    """Atomically verify ownership of the alternate email and update the user's primary email.

    Enforces:
      - Constant-time token-hash comparison + PostgreSQL row locks (`EmailChangeRequest` -> `User`).
      - Ownership binding (`request.user == user`), `PENDING`/unused/unexpired checks, and
        `user.email == request.previous_email` stale-token guard.
      - Dispatch-time suppression and ownership re-checks + PostgreSQL `UNIQUE` race protection.
      - Permanent preservation of the previous email's `EmailSuppression` record.
      - Revocation of other active sessions (preserving `current_session_key` for API session rotation).
      - FD-5 post-commit conditional security notice to previous email only if NOT suppressed.
    """
    cleaned_token = (raw_token or "").strip()
    if not cleaned_token:
        raise EmailRecoveryTokenError("This verification link is invalid or has expired.")

    expected_hash = hash_token(cleaned_token)

    try:
        with transaction.atomic():
            now = timezone.now()
            # Canonical lock order (User -> EmailChangeRequest) matches request_alternate_email_change()
            # to guarantee deadlock-free serialization under concurrent confirmations and requests.
            locked_user = User.objects.select_for_update().get(pk=user.pk)
            if not locked_user.is_account_usable:
                raise EmailRecoveryTokenError("This account is not eligible for email recovery.")

            change_req = (
                EmailChangeRequest.objects.select_for_update()
                .filter(user=locked_user, token_hash=expected_hash)
                .first()
            )
            if (
                change_req is None
                or not hmac.compare_digest(change_req.token_hash, expected_hash)
                or change_req.user_id != locked_user.pk
            ):
                raise EmailRecoveryTokenError("This verification link is invalid or has expired.")

            if (
                change_req.status != EmailChangeRequestStatus.PENDING
                or change_req.used_at is not None
                or change_req.confirmed_at is not None
                or now >= change_req.expires_at
            ):
                raise EmailRecoveryTokenError("This verification link is invalid or has expired.")

            if locked_user.email != change_req.previous_email:
                raise EmailRecoveryTokenError("This verification link is invalid or has expired.")

            # Re-check suppression on target email immediately before committing identity swap.
            if get_active_suppression(change_req.target_email) is not None:
                raise EmailRecoveryTokenError(
                    "This email address is no longer eligible to receive emails from GANTAV."
                )

            # Re-check ownership immediately before update (also enforced by DB UNIQUE constraint).
            # Use the uniform generic verification error so confirmation never reveals account ownership.
            if (
                User.objects.filter(email=change_req.target_email)
                .exclude(pk=locked_user.pk)
                .exists()
            ):
                raise EmailRecoveryTokenError("This verification link is invalid or has expired.")

            previous_email = locked_user.email
            new_email = change_req.target_email
            prev_masked = mask_email_for_audit(previous_email)
            new_masked = mask_email_for_audit(new_email)
            previous_was_suppressed = get_active_suppression(previous_email) is not None

            # Atomically update primary login identity (FD-1 & FD-2).
            locked_user.email = new_email
            locked_user.is_email_verified = True
            locked_user.email_verified_at = now
            if locked_user.account_status == AccountStatus.UNVERIFIED:
                locked_user.account_status = AccountStatus.ACTIVE
            locked_user.save(
                update_fields=[
                    "email",
                    "is_email_verified",
                    "email_verified_at",
                    "account_status",
                    "updated_at",
                ]
            )

            change_req.status = EmailChangeRequestStatus.CONFIRMED
            change_req.confirmed_at = now
            change_req.used_at = now
            change_req.save(update_fields=["status", "confirmed_at", "used_at", "updated_at"])

            # Defensive invalidation of any other pending requests for this user.
            EmailChangeRequest.objects.filter(
                user=locked_user,
                status=EmailChangeRequestStatus.PENDING,
            ).exclude(pk=change_req.pk).update(
                status=EmailChangeRequestStatus.CANCELLED,
                used_at=now,
                updated_at=now,
            )

            EmailChangeAudit.objects.create(
                user=locked_user,
                request=change_req,
                event_type=EmailChangeAuditEventType.CONFIRMED,
                previous_email_masked=prev_masked,
                target_email_masked=new_masked,
                previous_was_suppressed=previous_was_suppressed,
                detail="Primary email atomically updated after alternate-email verification.",
            )

            revoked_sessions = revoke_user_sessions(
                locked_user,
                exclude_session_key=current_session_key,
            )

            req_id_copy = change_req.pk
            transaction.on_commit(
                lambda: _dispatch_previous_email_security_notice_safe(
                    user=locked_user,
                    change_req_id=req_id_copy,
                    previous_email=previous_email,
                    previous_email_masked=prev_masked,
                    new_email_masked=new_masked,
                    previous_was_suppressed=previous_was_suppressed,
                )
            )

            return EmailChangeConfirmResult(
                user=locked_user,
                previous_email_masked=prev_masked,
                new_email_masked=new_masked,
                previous_was_suppressed=previous_was_suppressed,
                revoked_other_sessions=revoked_sessions,
            )
    except IntegrityError as exc:
        raise EmailRecoveryTokenError("This verification link is invalid or has expired.") from exc
