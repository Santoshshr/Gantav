from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import ActionToken, EmailChangeAudit, EmailChangeRequest, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("-created_at",)
    list_display = ("email", "full_name", "role", "account_status", "is_email_verified", "is_active", "created_at")
    list_filter = ("role", "account_status", "is_email_verified", "is_active")
    search_fields = ("email", "full_name")
    readonly_fields = ("id", "last_login", "email_verified_at", "accepted_terms_at", "created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("id", "email", "password")}),
        ("Identity", {"fields": ("full_name", "role", "account_status", "is_email_verified", "email_verified_at", "accepted_terms_at")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Timestamps", {"fields": ("last_login", "created_at", "updated_at")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "full_name", "role", "password1", "password2"),
            },
        ),
    )


@admin.register(ActionToken)
class ActionTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "purpose", "expires_at", "used_at", "created_at")
    list_filter = ("purpose",)
    search_fields = ("user__email",)
    readonly_fields = ("id", "user", "purpose", "token_hash", "expires_at", "used_at", "created_at", "updated_at")


@admin.register(EmailChangeRequest)
class EmailChangeRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "user_id", "status", "expires_at", "confirmed_at", "created_at")
    list_filter = ("status",)
    search_fields = ("id", "user__id")
    readonly_fields = (
        "id",
        "user",
        "previous_email",
        "target_email",
        "status",
        "expires_at",
        "confirmed_at",
        "used_at",
        "created_at",
        "updated_at",
    )
    exclude = ("token_hash",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EmailChangeAudit)
class EmailChangeAuditAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user_id",
        "event_type",
        "previous_email_masked",
        "target_email_masked",
        "previous_was_suppressed",
        "created_at",
    )
    list_filter = ("event_type", "previous_was_suppressed")
    search_fields = ("id", "user__id")
    readonly_fields = (
        "id",
        "user",
        "request",
        "event_type",
        "previous_email_masked",
        "target_email_masked",
        "previous_was_suppressed",
        "detail",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

