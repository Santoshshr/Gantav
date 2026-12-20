from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.shortcuts import render
from django.urls import reverse

from apps.core.admin import AppendOnlyReadOnlyAdminMixin, SuperAdminOnlyAdminMixin

from .models import (
    EmployerMembership,
    EmployerOrganization,
    EmployerOrganizationAuditLog,
)
from .services import (
    MIN_MODERATION_REASON_LENGTH,
    EmployerDomainError,
    approve_organization,
    reinstate_organization,
    reject_organization,
    suspend_organization,
)


@admin.register(EmployerOrganization)
class EmployerOrganizationAdmin(SuperAdminOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "name",
        "slug",
        "industry",
        "verification_status",
        "verified_at",
        "suspended_at",
        "created_at",
    )
    list_filter = ("verification_status",)
    search_fields = ("name", "slug", "legal_name", "registration_number", "contact_email")
    readonly_fields = (
        "id",
        "slug",
        "verification_status",
        "verified_at",
        "verified_by",
        "rejection_reason",
        "suspended_at",
        "suspension_reason",
        "suspended_from_status",
        "created_at",
        "updated_at",
    )
    actions = (
        "approve_selected_organizations",
        "reject_selected_organizations",
        "suspend_selected_organizations",
        "reinstate_selected_organizations",
    )

    @admin.action(description="Approve selected organizations (mark VERIFIED)")
    def approve_selected_organizations(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Active superadmin privileges are required.")
            return
        succeeded = 0
        skipped = 0
        for org_id in queryset.values_list("pk", flat=True):
            try:
                approve_organization(organization_id=org_id, actor=request.user)
                succeeded += 1
            except EmployerDomainError:
                skipped += 1
        messages.success(
            request,
            f"Approved {succeeded} organization(s)." + (f" Skipped {skipped}." if skipped else ""),
        )

    @admin.action(description="Reject selected organizations (reason required)")
    def reject_selected_organizations(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Active superadmin privileges are required.")
            return None
        return self._run_reason_action(
            request=request,
            queryset=queryset,
            action_name="reject_selected_organizations",
            title="Reject selected organizations",
            description="Provide a clear moderation reason. Rejected organizations cannot publish jobs publicly.",
            submit_label="Confirm Rejection",
            handler=reject_organization,
            verb="Rejected",
        )

    @admin.action(description="Suspend selected organizations (reason required)")
    def suspend_selected_organizations(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Active superadmin privileges are required.")
            return None
        return self._run_reason_action(
            request=request,
            queryset=queryset,
            action_name="suspend_selected_organizations",
            title="Suspend selected organizations",
            description="Provide a clear suspension reason. Suspended organizations are hidden from public search and cannot edit profiles or jobs.",
            submit_label="Confirm Suspension",
            handler=suspend_organization,
            verb="Suspended",
        )

    @admin.action(description="Reinstate selected SUSPENDED organizations")
    def reinstate_selected_organizations(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Active superadmin privileges are required.")
            return
        succeeded = 0
        skipped = 0
        for org_id in queryset.values_list("pk", flat=True):
            try:
                reinstate_organization(organization_id=org_id, actor=request.user)
                succeeded += 1
            except EmployerDomainError:
                skipped += 1
        messages.success(
            request,
            f"Reinstated {succeeded} organization(s)." + (f" Skipped {skipped}." if skipped else ""),
        )

    def _run_reason_action(
        self,
        *,
        request,
        queryset,
        action_name: str,
        title: str,
        description: str,
        submit_label: str,
        handler,
        verb: str,
    ):
        error_message = ""
        reason = request.POST.get("reason", "")
        if "apply" in request.POST:
            cleaned = " ".join(reason.strip().split())
            if len(cleaned) < MIN_MODERATION_REASON_LENGTH:
                error_message = (
                    f"A reason of at least {MIN_MODERATION_REASON_LENGTH} characters is required."
                )
            else:
                succeeded = 0
                skipped = 0
                for org_id in queryset.values_list("pk", flat=True):
                    try:
                        handler(organization_id=org_id, actor=request.user, reason=cleaned)
                        succeeded += 1
                    except EmployerDomainError:
                        skipped += 1
                messages.success(
                    request,
                    f"{verb} {succeeded} organization(s)."
                    + (f" Skipped {skipped}." if skipped else ""),
                )
                return None

        context = {
            **self.admin_site.each_context(request),
            "title": title,
            "description": description,
            "submit_label": submit_label,
            "action_name": action_name,
            "action_checkbox_name": ACTION_CHECKBOX_NAME,
            "queryset": queryset,
            "reason": reason,
            "error_message": error_message,
            "cancel_url": reverse("admin:employers_employerorganization_changelist"),
        }
        return render(request, "admin/moderation_reason_action.html", context)


@admin.register(EmployerMembership)
class EmployerMembershipAdmin(SuperAdminOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("user", "organization", "role", "is_active", "created_at")
    list_filter = ("role", "is_active")
    search_fields = ("user__email", "organization__name")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(EmployerOrganizationAuditLog)
class EmployerOrganizationAuditLogAdmin(AppendOnlyReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("organization", "action", "from_status", "to_status", "actor", "created_at")
    list_filter = ("action", "from_status", "to_status")
    search_fields = ("organization__name", "actor__email", "reason")
    readonly_fields = (
        "id",
        "organization",
        "action",
        "from_status",
        "to_status",
        "actor",
        "reason",
        "created_at",
        "updated_at",
    )





from apps.employers.models import EmployerInvitation, EmployerMembershipAuditLog  # noqa: E402


@admin.register(EmployerInvitation)
class EmployerInvitationAdmin(AppendOnlyReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "organization",
        "invited_email",
        "role",
        "status",
        "resend_count",
        "expires_at",
        "created_at",
    )
    list_filter = ("status", "role")
    search_fields = ("organization__name", "invited_email", "invited_by__email")
    exclude = ("token_hash",)
    readonly_fields = (
        "id",
        "organization",
        "invited_email",
        "role",
        "status",
        "invited_by",
        "accepted_by",
        "expires_at",
        "accepted_at",
        "revoked_at",
        "last_sent_at",
        "resend_count",
        "created_at",
        "updated_at",
    )


@admin.register(EmployerMembershipAuditLog)
class EmployerMembershipAuditLogAdmin(AppendOnlyReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "organization",
        "action",
        "target_email",
        "from_role",
        "to_role",
        "actor",
        "created_at",
    )
    list_filter = ("action",)
    search_fields = ("organization__name", "actor__email", "target_email")
    readonly_fields = (
        "id",
        "organization",
        "actor",
        "target_user",
        "invitation",
        "action",
        "target_email",
        "from_role",
        "to_role",
        "reason",
        "created_at",
        "updated_at",
    )
