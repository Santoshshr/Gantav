"""Restricted Django Admin for applications domain (no state-machine bypass or CV exposure)."""
from django.contrib import admin

from apps.applications.models import (
    ApplicationDocument,
    ApplicationDocumentConsent,
    ApplicationInternalNote,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationOutboxEvent,
    ApplicationStatusHistory,
    DocumentAccessLog,
    JobApplication,
)


class _StrictReadOnlyAdmin(admin.ModelAdmin):
    """Base admin for append-only audit and sensitive operational records."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(JobApplication)
class JobApplicationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "job",
        "candidate_profile",
        "status",
        "submitted_at",
        "last_status_changed_at",
    )
    list_filter = ("status", "submitted_at")
    search_fields = ("id", "job__title", "candidate_profile__user__email")
    # Status and lifecycle timestamps are strictly read-only to prevent bypassing state machine.
    readonly_fields = (
        "id",
        "job",
        "candidate_profile",
        "status",
        "cover_letter",
        "screening_answers",
        "candidate_snapshot",
        "idempotency_key",
        "submitted_at",
        "last_status_changed_at",
        "last_status_changed_by",
        "reviewed_at",
        "shortlisted_at",
        "hired_at",
        "rejected_at",
        "withdrawn_at",
        "rejection_reason",
        "withdrawal_reason",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ApplicationDocument)
class ApplicationDocumentAdmin(_StrictReadOnlyAdmin):
    list_display = (
        "id",
        "application",
        "candidate_profile",
        "file_extension",
        "file_size_bytes",
        "consent_granted",
        "consent_revoked",
        "selected_at",
    )
    list_filter = ("consent_granted", "consent_revoked", "file_extension")
    search_fields = ("id", "application__id", "source_document_id", "sha256_checksum")
    # Never expose raw storage keys or download links in admin
    readonly_fields = (
        "id",
        "application",
        "candidate_profile",
        "source_document_id",
        "original_filename",
        "file_extension",
        "mime_type",
        "file_size_bytes",
        "sha256_checksum",
        "selected_at",
        "consent_granted",
        "consent_revoked",
        "consent_revoked_at",
        "created_at",
        "updated_at",
    )
    exclude = ("document",)


@admin.register(ApplicationDocumentConsent)
class ApplicationDocumentConsentAdmin(_StrictReadOnlyAdmin):
    list_display = (
        "id",
        "application",
        "event_type",
        "purpose",
        "consent_version",
        "actor",
        "created_at",
    )
    list_filter = ("event_type", "purpose", "consent_version")
    search_fields = ("id", "application__id", "source_document_id", "actor__email")
    exclude = ("document",)


@admin.register(ApplicationStatusHistory)
class ApplicationStatusHistoryAdmin(_StrictReadOnlyAdmin):
    list_display = (
        "id",
        "application",
        "from_status",
        "to_status",
        "actor",
        "actor_role",
        "created_at",
    )
    list_filter = ("to_status", "actor_role")
    search_fields = ("id", "application__id", "actor__email", "correlation_id")


@admin.register(ApplicationInternalNote)
class ApplicationInternalNoteAdmin(_StrictReadOnlyAdmin):
    list_display = ("id", "application", "author", "author_role", "created_at")
    list_filter = ("author_role",)
    search_fields = ("id", "application__id", "author__email")


@admin.register(ApplicationInterview)
class ApplicationInterviewAdmin(_StrictReadOnlyAdmin):
    list_display = (
        "id",
        "application",
        "stage_name",
        "mode",
        "scheduled_start",
        "status",
        "outcome",
    )
    list_filter = ("mode", "status", "outcome")
    search_fields = ("id", "application__id", "stage_name")


@admin.register(ApplicationOffer)
class ApplicationOfferAdmin(_StrictReadOnlyAdmin):
    list_display = (
        "id",
        "application",
        "status",
        "salary_currency",
        "salary_amount",
        "salary_period",
        "issued_at",
    )
    list_filter = ("status", "salary_currency", "salary_period")
    search_fields = ("id", "application__id")


@admin.register(ApplicationOutboxEvent)
class ApplicationOutboxEventAdmin(_StrictReadOnlyAdmin):
    list_display = (
        "id",
        "event_type",
        "application",
        "organization",
        "job",
        "status",
        "attempts",
        "next_attempt_at",
        "lease_expires_at",
        "last_error",
        "created_at",
        "processed_at",
    )
    list_filter = ("event_type", "status")
    search_fields = ("id", "dedupe_key", "application__id", "organization__id", "job__id")
    exclude = ("locked_by",)


@admin.register(DocumentAccessLog)
class DocumentAccessLogAdmin(_StrictReadOnlyAdmin):
    list_display = (
        "id",
        "application",
        "organization",
        "employer_user",
        "membership_role",
        "access_result",
        "denial_reason",
        "created_at",
    )
    list_filter = ("access_result", "membership_role", "denial_reason")
    search_fields = ("id", "application__id", "employer_user__email", "correlation_id")

