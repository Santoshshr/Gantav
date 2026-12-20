"""Restricted Django admin for operational document lifecycle visibility (no CV downloads or credentials)."""
from django.contrib import admin

from .models import CandidateDocument


@admin.register(CandidateDocument)
class CandidateDocumentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "candidate_profile",
        "category",
        "file_extension",
        "file_size_bytes",
        "is_primary",
        "status",
        "scan_status",
        "deletion_attempts",
        "created_at",
    )
    list_filter = ("category", "status", "scan_status", "storage_backend", "is_primary")
    search_fields = ("id", "candidate_profile__user__email", "sha256_checksum")
    exclude = ("storage_key",)  # Avoid exposing raw object keys in admin forms
    readonly_fields = (
        "id",
        "candidate_profile",
        "category",
        "original_filename",
        "storage_backend",
        "file_extension",
        "mime_type",
        "file_size_bytes",
        "sha256_checksum",
        "is_primary",
        "status",
        "scan_status",
        "deleted_at",
        "deletion_attempts",
        "last_deletion_error",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

