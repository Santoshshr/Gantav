"""Centralized atomic services for employer organization verification and lifecycle."""
from __future__ import annotations

from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.applications.constants import OutboxEventType
from apps.core.admin import is_authorized_superadmin
from apps.employers.models import (
    PRE_SUSPENSION_STATUS_VALUES,
    EmployerMembership,
    EmployerOrganization,
    EmployerOrganizationAuditLog,
    MembershipRole,
    OrganizationAuditAction,
    OrganizationVerificationStatus,
)

MIN_MODERATION_REASON_LENGTH = 5


class EmployerDomainError(Exception):
    """Raised when an employer organization invariant or permission check fails."""


class EmployerTransitionError(EmployerDomainError):
    """Raised when an invalid organization lifecycle transition is attempted."""


def _assert_superadmin_actor(actor: User) -> None:
    if not is_authorized_superadmin(actor):
        raise EmployerDomainError("Active superadmin privileges are required for this action.")


def _normalize_reason(raw_reason: str, *, required: bool) -> str:
    cleaned = " ".join((raw_reason or "").strip().split())
    if required and len(cleaned) < MIN_MODERATION_REASON_LENGTH:
        raise EmployerDomainError(
            f"A reason of at least {MIN_MODERATION_REASON_LENGTH} characters is required."
        )
    return cleaned[:1000]


def _enqueue_org_outbox_event(
    *,
    organization: EmployerOrganization,
    event_type: str,
    audit_log: EmployerOrganizationAuditLog,
    payload: dict[str, object] | None = None,
) -> None:
    from apps.notifications.outbox import enqueue_outbox_event

    enqueue_outbox_event(
        event_type=event_type,
        dedupe_key=f"org:{organization.id}:{audit_log.action.lower()}:{audit_log.id}",
        organization=organization,
        payload=payload or {},
    )


@transaction.atomic
def approve_organization(
    *,
    organization_id: UUID,
    actor: User,
    reason: str = "",
) -> EmployerOrganization:
    """Superadmin approves a PENDING or REJECTED organization into VERIFIED status."""
    _assert_superadmin_actor(actor)
    cleaned_reason = _normalize_reason(reason, required=False)

    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    prev_status = org.verification_status
    if prev_status not in (
        OrganizationVerificationStatus.PENDING,
        OrganizationVerificationStatus.REJECTED,
    ):
        raise EmployerTransitionError(
            f"Cannot approve an organization in '{prev_status}' status."
        )

    now = timezone.now()
    org.verification_status = OrganizationVerificationStatus.VERIFIED
    org.verified_at = now
    org.verified_by = actor
    org.rejection_reason = ""
    org.save(
        update_fields=[
            "verification_status",
            "verified_at",
            "verified_by",
            "rejection_reason",
            "updated_at",
        ]
    )

    audit_log = EmployerOrganizationAuditLog.objects.create(
        organization=org,
        action=OrganizationAuditAction.APPROVE,
        from_status=prev_status,
        to_status=org.verification_status,
        actor=actor,
        reason=cleaned_reason,
    )
    _enqueue_org_outbox_event(
        organization=org,
        event_type=OutboxEventType.ORGANIZATION_APPROVED,
        audit_log=audit_log,
        payload={"from_status": prev_status, "to_status": org.verification_status},
    )
    return org


@transaction.atomic
def reject_organization(
    *,
    organization_id: UUID,
    actor: User,
    reason: str,
) -> EmployerOrganization:
    """Superadmin rejects a PENDING or VERIFIED organization with a mandatory reason."""
    _assert_superadmin_actor(actor)
    cleaned_reason = _normalize_reason(reason, required=True)

    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    prev_status = org.verification_status
    if prev_status not in (
        OrganizationVerificationStatus.PENDING,
        OrganizationVerificationStatus.VERIFIED,
    ):
        raise EmployerTransitionError(
            f"Cannot reject an organization in '{prev_status}' status."
        )

    org.verification_status = OrganizationVerificationStatus.REJECTED
    org.rejection_reason = cleaned_reason
    org.save(update_fields=["verification_status", "rejection_reason", "updated_at"])

    audit_log = EmployerOrganizationAuditLog.objects.create(
        organization=org,
        action=OrganizationAuditAction.REJECT,
        from_status=prev_status,
        to_status=org.verification_status,
        actor=actor,
        reason=cleaned_reason,
    )
    _enqueue_org_outbox_event(
        organization=org,
        event_type=OutboxEventType.ORGANIZATION_REJECTED,
        audit_log=audit_log,
        payload={
            "from_status": prev_status,
            "to_status": org.verification_status,
            "reason": cleaned_reason,
        },
    )
    return org


@transaction.atomic
def suspend_organization(
    *,
    organization_id: UUID,
    actor: User,
    reason: str,
) -> EmployerOrganization:
    """Superadmin suspends a PENDING, VERIFIED, or REJECTED organization, recording prior status."""
    _assert_superadmin_actor(actor)
    cleaned_reason = _normalize_reason(reason, required=True)

    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    prev_status = org.verification_status
    if prev_status not in PRE_SUSPENSION_STATUS_VALUES:
        raise EmployerTransitionError(
            f"Cannot suspend an organization in '{prev_status}' status."
        )

    now = timezone.now()
    org.verification_status = OrganizationVerificationStatus.SUSPENDED
    org.suspended_from_status = prev_status
    org.suspended_at = now
    org.suspension_reason = cleaned_reason
    org.save(
        update_fields=[
            "verification_status",
            "suspended_from_status",
            "suspended_at",
            "suspension_reason",
            "updated_at",
        ]
    )

    audit_log = EmployerOrganizationAuditLog.objects.create(
        organization=org,
        action=OrganizationAuditAction.SUSPEND,
        from_status=prev_status,
        to_status=org.verification_status,
        actor=actor,
        reason=cleaned_reason,
    )
    _enqueue_org_outbox_event(
        organization=org,
        event_type=OutboxEventType.ORGANIZATION_SUSPENDED,
        audit_log=audit_log,
        payload={
            "from_status": prev_status,
            "to_status": org.verification_status,
            "reason": cleaned_reason,
        },
    )
    return org


@transaction.atomic
def reinstate_organization(
    *,
    organization_id: UUID,
    actor: User,
    reason: str = "",
) -> EmployerOrganization:
    """Superadmin reinstates a SUSPENDED organization strictly to its recorded prior status."""
    _assert_superadmin_actor(actor)
    cleaned_reason = _normalize_reason(reason, required=False)

    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    if org.verification_status != OrganizationVerificationStatus.SUSPENDED:
        raise EmployerTransitionError(
            f"Only SUSPENDED organizations can be reinstated (current: '{org.verification_status}')."
        )

    restored_status = org.suspended_from_status
    if restored_status not in PRE_SUSPENSION_STATUS_VALUES:
        raise EmployerTransitionError("Suspended organization is missing a valid prior status.")

    org.verification_status = restored_status
    org.suspended_from_status = ""
    org.suspended_at = None
    org.suspension_reason = ""
    org.save(
        update_fields=[
            "verification_status",
            "suspended_from_status",
            "suspended_at",
            "suspension_reason",
            "updated_at",
        ]
    )

    audit_log = EmployerOrganizationAuditLog.objects.create(
        organization=org,
        action=OrganizationAuditAction.REINSTATE,
        from_status=OrganizationVerificationStatus.SUSPENDED,
        to_status=restored_status,
        actor=actor,
        reason=cleaned_reason,
    )
    _enqueue_org_outbox_event(
        organization=org,
        event_type=OutboxEventType.ORGANIZATION_REINSTATED,
        audit_log=audit_log,
        payload={
            "from_status": OrganizationVerificationStatus.SUSPENDED,
            "to_status": restored_status,
        },
    )
    return org


@transaction.atomic
def resubmit_organization_verification(
    *,
    organization_id: UUID,
    actor: User,
    note: str = "",
) -> EmployerOrganization:
    """Verified OWNER/ADMIN resubmits a REJECTED organization back to PENDING review."""
    if not (
        actor
        and actor.is_authenticated
        and getattr(actor, "is_account_usable", False)
        and actor.role == UserRole.EMPLOYER
        and actor.is_email_verified
    ):
        raise EmployerDomainError("An active, email-verified employer account is required.")

    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    membership = (
        EmployerMembership.objects.filter(
            user=actor,
            organization=org,
            is_active=True,
        )
        .first()
    )
    if not membership or membership.role not in (MembershipRole.OWNER, MembershipRole.ADMIN):
        raise EmployerDomainError(
            "Only organization owners or admins can resubmit verification."
        )

    if org.verification_status != OrganizationVerificationStatus.REJECTED:
        raise EmployerTransitionError(
            f"Only REJECTED organizations can be resubmitted (current: '{org.verification_status}')."
        )

    cleaned_note = _normalize_reason(note, required=False)
    org.verification_status = OrganizationVerificationStatus.PENDING
    org.rejection_reason = ""
    org.save(update_fields=["verification_status", "rejection_reason", "updated_at"])

    EmployerOrganizationAuditLog.objects.create(
        organization=org,
        action=OrganizationAuditAction.RESUBMIT,
        from_status=OrganizationVerificationStatus.REJECTED,
        to_status=OrganizationVerificationStatus.PENDING,
        actor=actor,
        reason=cleaned_note,
    )
    return org


@transaction.atomic
def update_organization_profile(
    *,
    organization_id: UUID,
    validated_data: dict[str, object],
) -> EmployerOrganization:
    """Atomically update employer organization profile fields under canonical org lock."""
    org = EmployerOrganization.objects.select_for_update().get(pk=organization_id)
    if org.verification_status == OrganizationVerificationStatus.SUSPENDED:
        raise EmployerTransitionError("Suspended organizations cannot update their profile.")

    old_name = org.name
    for field, value in validated_data.items():
        setattr(org, field, value)
    org.save()

    if org.name != old_name:
        from apps.jobs.services import refresh_organization_jobs_search_vectors

        refresh_organization_jobs_search_vectors(org)
    return org

