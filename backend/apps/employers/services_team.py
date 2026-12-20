"""Atomic, concurrency-safe services for employer team invitations and membership."""
from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.applications.constants import OutboxEventType
from apps.employers.models import (
    EmployerInvitation,
    EmployerInvitationStatus,
    EmployerMembership,
    EmployerMembershipAuditLog,
    EmployerOrganization,
    MembershipAuditAction,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.employers.services import EmployerDomainError, EmployerTransitionError
from apps.employers.token_crypto import (
    encrypt_token_for_outbox,
    generate_invitation_token,
    hash_invitation_token,
)

INVITATION_EXPIRY_DAYS = 7
MAX_INVITATION_RESENDS = 3
INVITATION_RESEND_COOLDOWN = timedelta(minutes=5)

ADMIN_MANAGEABLE_ROLES = frozenset({MembershipRole.RECRUITER, MembershipRole.VIEWER})


class EmployerPermissionError(EmployerDomainError):
    """Raised when an actor lacks organization-level role permission."""


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def _get_actor_membership(org: EmployerOrganization, actor: User) -> EmployerMembership:
    membership = (
        EmployerMembership.objects.select_for_update()
        .filter(organization=org, user=actor, is_active=True)
        .first()
    )
    if not membership:
        raise EmployerPermissionError("You are not an active member of this organization.")
    return membership


def _assert_can_manage_role(actor_role: str, target_role: str) -> None:
    if actor_role == MembershipRole.OWNER:
        return
    if actor_role == MembershipRole.ADMIN and target_role in ADMIN_MANAGEABLE_ROLES:
        return
    raise EmployerPermissionError(
        "You do not have permission to manage this membership role."
    )


def _enqueue_team_outbox_event(
    *,
    organization: EmployerOrganization,
    event_type: str,
    dedupe_key: str,
    payload: dict[str, object],
) -> None:
    from apps.notifications.outbox import enqueue_outbox_event

    enqueue_outbox_event(
        event_type=event_type,
        dedupe_key=dedupe_key,
        organization=organization,
        payload=payload,
    )


@transaction.atomic
def create_invitation(
    *,
    organization_id: UUID,
    actor: User,
    invited_email: str,
    role: str,
) -> EmployerInvitation:
    """Create a pending employer invitation (VERIFIED org only, canonical lock order)."""
    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    actor_membership = _get_actor_membership(org, actor)

    if role not in MembershipRole.values:
        raise EmployerDomainError("Invalid membership role.")
    _assert_can_manage_role(actor_membership.role, role)

    if org.verification_status != OrganizationVerificationStatus.VERIFIED:
        raise EmployerTransitionError(
            "Only verified organizations can send team invitations."
        )

    clean_email = normalize_email(invited_email)
    if not clean_email or "@" not in clean_email:
        raise EmployerDomainError("A valid email address is required.")

    # Prevent inviting an already-active member of this organization
    if EmployerMembership.objects.filter(
        organization=org, user__email__iexact=clean_email, is_active=True
    ).exists():
        raise EmployerTransitionError("This user is already an active member of the organization.")

    now = timezone.now()
    # Lazily expire any stale PENDING invitations for this org+email
    EmployerInvitation.objects.filter(
        organization=org,
        invited_email=clean_email,
        status=EmployerInvitationStatus.PENDING,
        expires_at__lte=now,
    ).update(status=EmployerInvitationStatus.EXPIRED, updated_at=now)

    raw_token = generate_invitation_token()
    token_hash = hash_invitation_token(raw_token)
    expires_at = now + timedelta(days=INVITATION_EXPIRY_DAYS)

    try:
        with transaction.atomic():
            invitation = EmployerInvitation.objects.create(
                organization=org,
                invited_email=clean_email,
                role=role,
                status=EmployerInvitationStatus.PENDING,
                token_hash=token_hash,
                invited_by=actor,
                expires_at=expires_at,
                last_sent_at=now,
                resend_count=0,
            )
    except IntegrityError as exc:
        raise EmployerTransitionError(
            "An active invitation already exists for this email in this organization."
        ) from exc

    EmployerMembershipAuditLog.objects.create(
        organization=org,
        actor=actor,
        invitation=invitation,
        action=MembershipAuditAction.INVITE_CREATED,
        target_email=clean_email,
        to_role=role,
    )

    _enqueue_team_outbox_event(
        organization=org,
        event_type=OutboxEventType.EMPLOYER_INVITATION_SENT,
        dedupe_key=f"emp_inv:{invitation.id}:sent:0",
        payload={
            "invitation_id": str(invitation.id),
            "invited_email": clean_email,
            "role": role,
            "encrypted_token": encrypt_token_for_outbox(raw_token),
            "expires_at": expires_at.isoformat(),
        },
    )
    return invitation


@transaction.atomic
def resend_invitation(
    *,
    organization_id: UUID,
    invitation_id: UUID,
    actor: User,
) -> EmployerInvitation:
    """Rotate token and resend a PENDING, unexpired invitation within cooldown/limit."""
    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    actor_membership = _get_actor_membership(org, actor)

    invitation = (
        EmployerInvitation.objects.select_for_update()
        .filter(id=invitation_id, organization=org)
        .first()
    )
    if not invitation:
        raise EmployerInvitation.DoesNotExist("Invitation not found.")

    _assert_can_manage_role(actor_membership.role, invitation.role)

    if org.verification_status != OrganizationVerificationStatus.VERIFIED:
        raise EmployerTransitionError(
            "Only verified organizations can resend team invitations."
        )

    now = timezone.now()
    if invitation.status != EmployerInvitationStatus.PENDING:
        raise EmployerTransitionError("Only pending invitations can be resent.")
    if invitation.expires_at <= now:
        invitation.status = EmployerInvitationStatus.EXPIRED
        invitation.save(update_fields=["status", "updated_at"])
        raise EmployerTransitionError("Expired invitations cannot be resent.")
    if invitation.resend_count >= MAX_INVITATION_RESENDS:
        raise EmployerTransitionError(
            f"Maximum resend limit ({MAX_INVITATION_RESENDS}) reached for this invitation."
        )
    if invitation.last_sent_at and (now - invitation.last_sent_at) < INVITATION_RESEND_COOLDOWN:
        raise EmployerTransitionError(
            "Please wait at least 5 minutes before resending this invitation."
        )

    raw_token = generate_invitation_token()
    invitation.token_hash = hash_invitation_token(raw_token)
    invitation.resend_count += 1
    invitation.last_sent_at = now
    invitation.expires_at = now + timedelta(days=INVITATION_EXPIRY_DAYS)
    invitation.save(
        update_fields=["token_hash", "resend_count", "last_sent_at", "expires_at", "updated_at"]
    )

    EmployerMembershipAuditLog.objects.create(
        organization=org,
        actor=actor,
        invitation=invitation,
        action=MembershipAuditAction.INVITE_RESENT,
        target_email=invitation.invited_email,
        to_role=invitation.role,
    )

    _enqueue_team_outbox_event(
        organization=org,
        event_type=OutboxEventType.EMPLOYER_INVITATION_RESENT,
        dedupe_key=f"emp_inv:{invitation.id}:resent:{invitation.resend_count}",
        payload={
            "invitation_id": str(invitation.id),
            "invited_email": invitation.invited_email,
            "role": invitation.role,
            "encrypted_token": encrypt_token_for_outbox(raw_token),
            "expires_at": invitation.expires_at.isoformat(),
        },
    )
    return invitation


@transaction.atomic
def revoke_invitation(
    *,
    organization_id: UUID,
    invitation_id: UUID,
    actor: User,
) -> EmployerInvitation:
    """Revoke a PENDING invitation immediately (invalidating its token)."""
    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    actor_membership = _get_actor_membership(org, actor)

    invitation = (
        EmployerInvitation.objects.select_for_update()
        .filter(id=invitation_id, organization=org)
        .first()
    )
    if not invitation:
        raise EmployerInvitation.DoesNotExist("Invitation not found.")

    _assert_can_manage_role(actor_membership.role, invitation.role)

    if invitation.status != EmployerInvitationStatus.PENDING:
        raise EmployerTransitionError("Only pending invitations can be revoked.")

    now = timezone.now()
    invitation.status = EmployerInvitationStatus.REVOKED
    invitation.revoked_at = now
    # Rotate token_hash to an unmatchable value so the old token can never be replayed
    invitation.token_hash = hash_invitation_token(generate_invitation_token())
    invitation.save(update_fields=["status", "revoked_at", "token_hash", "updated_at"])

    EmployerMembershipAuditLog.objects.create(
        organization=org,
        actor=actor,
        invitation=invitation,
        action=MembershipAuditAction.INVITE_REVOKED,
        target_email=invitation.invited_email,
        from_role=invitation.role,
    )

    _enqueue_team_outbox_event(
        organization=org,
        event_type=OutboxEventType.EMPLOYER_INVITATION_REVOKED,
        dedupe_key=f"emp_inv:{invitation.id}:revoked",
        payload={
            "invitation_id": str(invitation.id),
            "invited_email": invitation.invited_email,
            "role": invitation.role,
        },
    )
    return invitation


@transaction.atomic
def accept_invitation(*, raw_token: str, actor: User) -> EmployerMembership:
    """Accept an invitation enforcing the mandatory founder-approved policy."""
    if not actor or not actor.is_authenticated or not getattr(actor, "is_account_usable", False):
        raise EmployerPermissionError("An active account is required to accept an invitation.")
    if actor.role != UserRole.EMPLOYER:
        raise EmployerPermissionError("Only employer accounts can accept team invitations.")
    if not actor.is_email_verified:
        raise EmployerPermissionError(
            "You must verify your email address before accepting an invitation."
        )

    cleaned_token = (raw_token or "").strip()
    if not cleaned_token:
        raise EmployerDomainError("Invitation token is required.")

    token_hash = hash_invitation_token(cleaned_token)
    inv_lookup = EmployerInvitation.objects.filter(token_hash=token_hash).only("id", "organization_id").first()
    if not inv_lookup:
        raise EmployerDomainError("Invalid or expired invitation token.")

    # Canonical lock order: EmployerOrganization -> EmployerMembership -> EmployerInvitation
    org = EmployerOrganization.objects.select_for_update().get(pk=inv_lookup.organization_id)
    invitation = EmployerInvitation.objects.select_for_update().get(pk=inv_lookup.id)

    now = timezone.now()
    if invitation.status != EmployerInvitationStatus.PENDING:
        raise EmployerTransitionError("This invitation is no longer valid.")
    if invitation.expires_at <= now:
        invitation.status = EmployerInvitationStatus.EXPIRED
        invitation.save(update_fields=["status", "updated_at"])
        raise EmployerTransitionError("This invitation has expired.")

    if org.verification_status != OrganizationVerificationStatus.VERIFIED:
        raise EmployerTransitionError(
            "Invitations cannot be accepted while the organization is not verified."
        )

    if normalize_email(actor.email) != invitation.invited_email:
        raise EmployerPermissionError(
            "Your verified email address does not match the invited email address."
        )

    existing_membership = (
        EmployerMembership.objects.select_for_update()
        .filter(organization=org, user=actor)
        .first()
    )
    if existing_membership:
        if existing_membership.is_active:
            raise EmployerTransitionError("You are already an active member of this organization.")
        existing_membership.role = invitation.role
        existing_membership.is_active = True
        existing_membership.save(update_fields=["role", "is_active", "updated_at"])
        membership = existing_membership
    else:
        membership = EmployerMembership.objects.create(
            organization=org,
            user=actor,
            role=invitation.role,
            is_active=True,
        )

    invitation.status = EmployerInvitationStatus.ACCEPTED
    invitation.accepted_by = actor
    invitation.accepted_at = now
    invitation.token_hash = hash_invitation_token(generate_invitation_token())
    invitation.save(
        update_fields=["status", "accepted_by", "accepted_at", "token_hash", "updated_at"]
    )

    EmployerMembershipAuditLog.objects.create(
        organization=org,
        actor=actor,
        target_user=actor,
        invitation=invitation,
        action=MembershipAuditAction.INVITE_ACCEPTED,
        target_email=invitation.invited_email,
        to_role=invitation.role,
    )

    _enqueue_team_outbox_event(
        organization=org,
        event_type=OutboxEventType.EMPLOYER_INVITATION_ACCEPTED,
        dedupe_key=f"emp_inv:{invitation.id}:accepted",
        payload={
            "invitation_id": str(invitation.id),
            "accepted_by_email": actor.email,
            "role": invitation.role,
        },
    )
    return membership


@transaction.atomic
def update_member_role(
    *,
    organization_id: UUID,
    membership_id: UUID,
    actor: User,
    new_role: str,
) -> EmployerMembership:
    """Update an active member's role with last-OWNER and privilege-escalation safeguards."""
    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    actor_membership = _get_actor_membership(org, actor)

    if new_role not in MembershipRole.values:
        raise EmployerDomainError("Invalid membership role.")

    target = (
        EmployerMembership.objects.select_for_update()
        .select_related("user")
        .filter(id=membership_id, organization=org, is_active=True)
        .first()
    )
    if not target:
        raise EmployerMembership.DoesNotExist("Active membership not found.")

    if target.user_id == actor.id:
        raise EmployerPermissionError("You cannot change your own role.")

    _assert_can_manage_role(actor_membership.role, target.role)
    _assert_can_manage_role(actor_membership.role, new_role)

    if target.role == new_role:
        return target

    if target.role == MembershipRole.OWNER and new_role != MembershipRole.OWNER:
        active_owners = list(
            EmployerMembership.objects.select_for_update().filter(
                organization=org, role=MembershipRole.OWNER, is_active=True
            )
        )
        if len(active_owners) <= 1:
            raise EmployerTransitionError(
                "Cannot demote the last active owner of the organization."
            )

    prev_role = target.role
    target.role = new_role
    target.save(update_fields=["role", "updated_at"])

    EmployerMembershipAuditLog.objects.create(
        organization=org,
        actor=actor,
        target_user=target.user,
        action=MembershipAuditAction.MEMBER_ROLE_CHANGED,
        target_email=target.user.email,
        from_role=prev_role,
        to_role=new_role,
    )
    return target


@transaction.atomic
def remove_member(
    *,
    organization_id: UUID,
    membership_id: UUID,
    actor: User,
) -> EmployerMembership:
    """Soft-deactivate a member with last-OWNER and role-hierarchy safeguards."""
    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    actor_membership = _get_actor_membership(org, actor)

    target = (
        EmployerMembership.objects.select_for_update()
        .select_related("user")
        .filter(id=membership_id, organization=org, is_active=True)
        .first()
    )
    if not target:
        raise EmployerMembership.DoesNotExist("Active membership not found.")

    if target.user_id == actor.id:
        raise EmployerDomainError("Use the leave organization endpoint to remove yourself.")

    _assert_can_manage_role(actor_membership.role, target.role)

    if target.role == MembershipRole.OWNER:
        active_owners = list(
            EmployerMembership.objects.select_for_update().filter(
                organization=org, role=MembershipRole.OWNER, is_active=True
            )
        )
        if len(active_owners) <= 1:
            raise EmployerTransitionError(
                "Cannot remove the last active owner of the organization."
            )

    target.is_active = False
    target.save(update_fields=["is_active", "updated_at"])

    EmployerMembershipAuditLog.objects.create(
        organization=org,
        actor=actor,
        target_user=target.user,
        action=MembershipAuditAction.MEMBER_REMOVED,
        target_email=target.user.email,
        from_role=target.role,
    )
    return target


@transaction.atomic
def leave_organization(*, organization_id: UUID, actor: User) -> EmployerMembership:
    """Allow an active member to leave voluntarily unless they are the last active OWNER."""
    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    membership = _get_actor_membership(org, actor)

    if membership.role == MembershipRole.OWNER:
        active_owners = list(
            EmployerMembership.objects.select_for_update().filter(
                organization=org, role=MembershipRole.OWNER, is_active=True
            )
        )
        if len(active_owners) <= 1:
            raise EmployerTransitionError(
                "You cannot leave because you are the last active owner. Promote another owner first."
            )

    membership.is_active = False
    membership.save(update_fields=["is_active", "updated_at"])

    EmployerMembershipAuditLog.objects.create(
        organization=org,
        actor=actor,
        target_user=actor,
        action=MembershipAuditAction.MEMBER_LEFT,
        target_email=actor.email,
        from_role=membership.role,
    )
    return membership

