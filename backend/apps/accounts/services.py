"""Business logic services for authentication, registration, tokens, and sessions."""
import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import password_validation
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import AccountStatus, ActionToken, TokenPurpose, User, UserManager, UserRole
from apps.candidates.models import JobSeekerProfile
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    generate_unique_org_slug,
)
from apps.notifications.services import (
    EmailDeliveryError,
    EmailSuppressedError,
    send_password_reset_email,
    send_verification_email,
)

logger = logging.getLogger(__name__)


class TokenValidationError(Exception):
    """Raised when an action token is invalid, expired, or already used."""


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_action_token(user: User, purpose: str, ttl_minutes: int) -> str:
    """Create a cryptographically secure single-use token, invalidating prior unused ones."""
    now = timezone.now()
    ActionToken.objects.filter(user=user, purpose=purpose, used_at__isnull=True).update(used_at=now)
    raw_token = secrets.token_urlsafe(32)
    ActionToken.objects.create(
        user=user,
        purpose=purpose,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=ttl_minutes),
    )
    return raw_token


@transaction.atomic
def consume_action_token(raw_token: str, purpose: str) -> ActionToken:
    """Atomically validate and mark a single-use token as consumed."""
    token_hash = hash_token((raw_token or "").strip())
    token = (
        ActionToken.objects.select_for_update()
        .select_related("user")
        .filter(token_hash=token_hash, purpose=purpose)
        .first()
    )
    if not token or token.is_used or token.is_expired:
        raise TokenValidationError("This link is invalid or has expired.")
    token.used_at = timezone.now()
    token.save(update_fields=["used_at", "updated_at"])
    return token


def revoke_user_sessions(user: User, exclude_session_key: str | None = None) -> int:
    """Invalidate active database-backed Django sessions belonging to `user`."""
    user_id_str = str(user.pk)
    revoked = 0
    for session in Session.objects.filter(expire_date__gte=timezone.now()).iterator():
        if exclude_session_key and session.session_key == exclude_session_key:
            continue
        data = session.get_decoded()
        if str(data.get("_auth_user_id", "")) == user_id_str:
            session.delete()
            revoked += 1
    return revoked


def _dispatch_verification_email_safe(user: User, raw_token: str) -> None:
    try:
        send_verification_email(
            recipient_email=user.email,
            recipient_name=user.full_name,
            raw_token=raw_token,
        )
    except EmailSuppressedError as exc:
        logger.warning(
            "Verification email suppressed for user %s (reason=%s)",
            user.pk,
            exc.suppression_reason,
        )
    except EmailDeliveryError:
        logger.warning("Verification email delivery failed for user %s", user.pk)


def _dispatch_password_reset_email_safe(user: User, raw_token: str) -> None:
    try:
        send_password_reset_email(
            recipient_email=user.email,
            recipient_name=user.full_name,
            raw_token=raw_token,
        )
    except EmailSuppressedError as exc:
        logger.warning(
            "Password reset email suppressed for user %s (reason=%s)",
            user.pk,
            exc.suppression_reason,
        )
    except EmailDeliveryError:
        logger.warning("Password reset email delivery failed for user %s", user.pk)


@transaction.atomic
def register_job_seeker(
    *,
    full_name: str,
    email: str,
    password: str,
) -> User:
    """Atomically create a JOB_SEEKER user, profile, and email verification token."""
    user = User.objects.create_user(
        email=email,
        password=password,
        full_name=full_name,
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.UNVERIFIED,
        accepted_terms_at=timezone.now(),
    )
    JobSeekerProfile.objects.create(user=user, full_name=user.full_name)
    raw_token = create_action_token(
        user=user,
        purpose=TokenPurpose.EMAIL_VERIFICATION,
        ttl_minutes=settings.EMAIL_VERIFICATION_TOKEN_TTL_MINUTES,
    )
    transaction.on_commit(lambda: _dispatch_verification_email_safe(user, raw_token))
    return user


@transaction.atomic
def register_employer(
    *,
    full_name: str,
    email: str,
    password: str,
    organization_name: str,
) -> tuple[User, EmployerOrganization, EmployerMembership]:
    """Atomically create an EMPLOYER user, EmployerOrganization, OWNER membership, and token."""
    user = User.objects.create_user(
        email=email,
        password=password,
        full_name=full_name,
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.UNVERIFIED,
        accepted_terms_at=timezone.now(),
    )
    org = EmployerOrganization.objects.create(
        name=organization_name.strip(),
        slug=generate_unique_org_slug(organization_name),
        contact_email=user.email,
    )
    membership = EmployerMembership.objects.create(
        user=user,
        organization=org,
        role=MembershipRole.OWNER,
        is_active=True,
    )
    raw_token = create_action_token(
        user=user,
        purpose=TokenPurpose.EMAIL_VERIFICATION,
        ttl_minutes=settings.EMAIL_VERIFICATION_TOKEN_TTL_MINUTES,
    )
    transaction.on_commit(lambda: _dispatch_verification_email_safe(user, raw_token))
    return user, org, membership


@transaction.atomic
def verify_email_with_token(raw_token: str) -> User:
    """Verify user email using a single-use token and activate UNVERIFIED accounts."""
    token = consume_action_token(raw_token, TokenPurpose.EMAIL_VERIFICATION)
    user = token.user
    if not user.is_account_usable:
        raise TokenValidationError("This account cannot be verified.")
    user.is_email_verified = True
    user.email_verified_at = timezone.now()
    if user.account_status == AccountStatus.UNVERIFIED:
        user.account_status = AccountStatus.ACTIVE
    user.save(update_fields=["is_email_verified", "email_verified_at", "account_status", "updated_at"])
    return user


def resend_verification_email_for_address(email: str) -> None:
    """Resend verification email silently (prevents account enumeration)."""
    normalized = UserManager.normalize_email(email)
    user = User.objects.filter(email=normalized).first()
    if not user or not user.is_account_usable or user.is_email_verified:
        return
    raw_token = create_action_token(
        user=user,
        purpose=TokenPurpose.EMAIL_VERIFICATION,
        ttl_minutes=settings.EMAIL_VERIFICATION_TOKEN_TTL_MINUTES,
    )
    _dispatch_verification_email_safe(user, raw_token)


def request_password_reset_for_address(email: str) -> None:
    """Issue a password reset token silently (prevents account enumeration)."""
    normalized = UserManager.normalize_email(email)
    user = User.objects.filter(email=normalized).first()
    if not user or not user.is_account_usable:
        return
    raw_token = create_action_token(
        user=user,
        purpose=TokenPurpose.PASSWORD_RESET,
        ttl_minutes=settings.PASSWORD_RESET_TOKEN_TTL_MINUTES,
    )
    _dispatch_password_reset_email_safe(user, raw_token)


@transaction.atomic
def confirm_password_reset(*, raw_token: str, new_password: str) -> User:
    """Reset password with a single-use token and revoke all active sessions."""
    token = consume_action_token(raw_token, TokenPurpose.PASSWORD_RESET)
    user = token.user
    if not user.is_account_usable:
        raise TokenValidationError("This account is not active.")
    password_validation.validate_password(new_password, user=user)
    user.set_password(new_password)
    user.save(update_fields=["password", "updated_at"])
    revoke_user_sessions(user)
    return user


@transaction.atomic
def change_user_password(
    *,
    user: User,
    new_password: str,
    current_session_key: str | None = None,
) -> None:
    """Update password for an authenticated user and revoke other sessions."""
    password_validation.validate_password(new_password, user=user)
    user.set_password(new_password)
    user.save(update_fields=["password", "updated_at"])
    revoke_user_sessions(user, exclude_session_key=current_session_key)

