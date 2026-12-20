"""Centralized RBAC and verification permission classes for GANTAV."""
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.accounts.models import UserRole


class IsActiveAccount(BasePermission):
    """Ensure the authenticated user account is active and not suspended/deactivated."""

    message = "Your account is not active."

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and getattr(user, "is_account_usable", False))


class IsEmailVerified(IsActiveAccount):
    """Require an active, email-verified account for all requests (including Phase 4 R2 access)."""

    message = "Email verification is required to perform this action."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and bool(request.user.is_email_verified)


class IsEmailVerifiedForWrite(IsActiveAccount):
    """Allow safe reads for active accounts, but require email verification for unsafe writes."""

    message = "Please verify your email address before modifying your profile or account data."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user.is_email_verified)


class IsJobSeeker(IsActiveAccount):
    """Allow access only to active JOB_SEEKER accounts."""

    message = "Job seeker access is required."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and request.user.role == UserRole.JOB_SEEKER


class IsEmployer(IsActiveAccount):
    """Allow access only to active EMPLOYER accounts."""

    message = "Employer access is required."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and request.user.role == UserRole.EMPLOYER


class IsSuperAdmin(IsActiveAccount):
    """Allow access only to explicitly provisioned active SUPERADMIN accounts."""

    message = "Superadmin access is required."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return (
            super().has_permission(request, view)
            and request.user.role == UserRole.SUPERADMIN
            and bool(request.user.is_superuser)
        )
