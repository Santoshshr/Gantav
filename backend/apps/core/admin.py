"""Shared Superadmin-only and read-only Django Admin mixins for GANTAV."""
from __future__ import annotations

from django.contrib import admin

from apps.accounts.models import UserRole


def is_authorized_superadmin(user: object) -> bool:
    """Return True strictly for active, usable GANTAV SUPERADMIN accounts."""
    return bool(
        user
        and getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
        and getattr(user, "is_account_usable", False)
        and getattr(user, "is_staff", False)
        and getattr(user, "is_superuser", False)
        and getattr(user, "role", None) == UserRole.SUPERADMIN
    )


class SuperAdminOnlyAdminMixin:
    """Restrict Django Admin module, view, add, and change access to active SUPERADMINs.

    Ordinary Django `is_staff=True` accounts are denied access. Hard deletion is
    disabled by default and `delete_selected` is stripped from bulk actions.
    """

    @staticmethod
    def _is_authorized_superadmin(request) -> bool:
        return is_authorized_superadmin(getattr(request, "user", None))

    def has_module_permission(self, request) -> bool:
        return self._is_authorized_superadmin(request)

    def has_view_permission(self, request, obj=None) -> bool:
        return self._is_authorized_superadmin(request)

    def has_add_permission(self, request) -> bool:
        return self._is_authorized_superadmin(request)

    def has_change_permission(self, request, obj=None) -> bool:
        return self._is_authorized_superadmin(request)

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)  # type: ignore[misc]
        actions.pop("delete_selected", None)
        return actions


class AppendOnlyReadOnlyAdminMixin(SuperAdminOnlyAdminMixin):
    """Strictly read-only Superadmin Django Admin for append-only audit logs."""

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

