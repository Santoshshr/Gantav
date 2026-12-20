"""Object-level permission classes enforcing employer organization isolation."""
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.employers.models import EmployerMembership, EmployerOrganization, MembershipRole


class CanAccessOrganization(BasePermission):
    """Verify active membership for read and OWNER/ADMIN membership for write."""

    message = "You do not have permission to access this organization."

    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        obj: EmployerOrganization,
    ) -> bool:
        membership = EmployerMembership.objects.filter(
            user=request.user,
            organization=obj,
            is_active=True,
        ).first()
        if not membership:
            return False
        if request.method in SAFE_METHODS:
            return True
        return membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN)

