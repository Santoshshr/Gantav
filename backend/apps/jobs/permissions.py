"""Employer organization membership resolution and object-level job permissions."""
from __future__ import annotations

from uuid import UUID

from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.employers.models import EmployerMembership, MembershipRole
from apps.jobs.models import JobPosting

JOB_WRITER_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.RECRUITER)
JOB_ARCHIVER_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)


def resolve_authorized_membership(
    *,
    user: User,
    organization_id: UUID | str | None = None,
    require_write: bool = False,
) -> EmployerMembership:
    """Resolve and authorize the employer's active membership (supports multi-org users).

    Never trusts a client-supplied `organization_id` without verifying active membership.
    """
    qs = EmployerMembership.objects.select_related("organization").filter(
        user=user,
        is_active=True,
    )
    if organization_id:
        try:
            org_uuid = UUID(str(organization_id))
        except ValueError as exc:
            raise PermissionDenied("Invalid organization identifier.") from exc
        membership = qs.filter(organization_id=org_uuid).first()
        if not membership:
            raise PermissionDenied("You do not have active membership in this organization.")
    else:
        membership = qs.order_by("created_at").first()
        if not membership:
            raise NotFound("No active employer organization membership found.")

    if require_write and membership.role not in JOB_WRITER_ROLES:
        raise PermissionDenied("Your organization membership role is read-only for jobs.")

    return membership


def get_user_active_organization_ids(user: User) -> list[UUID]:
    return list(
        EmployerMembership.objects.filter(user=user, is_active=True).values_list(
            "organization_id",
            flat=True,
        )
    )


class CanManageOrganizationJob(BasePermission):
    """Object-level permission enforcing tenant isolation and membership role on JobPosting."""

    message = "You do not have permission to access or modify this job."

    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        obj: JobPosting,
    ) -> bool:
        membership = EmployerMembership.objects.filter(
            user=request.user,
            organization_id=obj.organization_id,
            is_active=True,
        ).first()
        if not membership:
            return False
        if request.method in SAFE_METHODS:
            return True
        return membership.role in JOB_WRITER_ROLES

