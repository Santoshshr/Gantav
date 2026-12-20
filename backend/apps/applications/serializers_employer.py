"""Strict, role-aware DRF serializers for employer recruitment APIs."""
from __future__ import annotations

from drf_spectacular.utils import OpenApiTypes, extend_schema_field
from rest_framework import serializers

from apps.applications.constants import (
    CV_ELIGIBLE_JOB_STATUSES,
    CV_INELIGIBLE_APPLICATION_STATUSES,
    ApplicationStatus,
    InterviewMode,
    InterviewOutcome,
    InterviewStatus,
    OfferStatus,
)
from apps.applications.models import (
    ApplicationDocument,
    ApplicationInternalNote,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationStatusHistory,
    JobApplication,
)
from apps.applications.permissions import OFFER_MANAGER_ROLES
from apps.applications.serializers import _StrictInputSerializer
from apps.employers.models import MembershipRole
from apps.jobs.models import SalaryPeriod


class EmployerApplicationTransitionSerializer(_StrictInputSerializer):
    to_status = serializers.ChoiceField(choices=ApplicationStatus.choices)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")
    expected_from_status = serializers.ChoiceField(
        choices=ApplicationStatus.choices,
        required=False,
        allow_null=True,
        default=None,
    )


class EmployerInternalNoteCreateSerializer(_StrictInputSerializer):
    body = serializers.CharField(required=True, min_length=1, max_length=3000)


class EmployerInterviewCreateSerializer(_StrictInputSerializer):
    stage_name = serializers.CharField(required=True, min_length=2, max_length=120)
    mode = serializers.ChoiceField(choices=InterviewMode.choices, default=InterviewMode.VIDEO)
    scheduled_start = serializers.DateTimeField(required=True)
    scheduled_end = serializers.DateTimeField(required=True)
    timezone_name = serializers.CharField(required=False, max_length=64, default="Asia/Kathmandu")
    location_or_instructions = serializers.CharField(
        required=False, allow_blank=True, max_length=1500, default=""
    )
    advance_to_interview_status = serializers.BooleanField(required=False, default=False)


class EmployerInterviewUpdateSerializer(_StrictInputSerializer):
    stage_name = serializers.CharField(required=False, min_length=2, max_length=120)
    mode = serializers.ChoiceField(choices=InterviewMode.choices, required=False)
    scheduled_start = serializers.DateTimeField(required=False)
    scheduled_end = serializers.DateTimeField(required=False)
    timezone_name = serializers.CharField(required=False, max_length=64)
    location_or_instructions = serializers.CharField(required=False, allow_blank=True, max_length=1500)
    status = serializers.ChoiceField(choices=InterviewStatus.choices, required=False)
    outcome = serializers.ChoiceField(choices=InterviewOutcome.choices, required=False)
    internal_feedback = serializers.CharField(required=False, allow_blank=True, max_length=3000)


class EmployerInterviewCancelSerializer(_StrictInputSerializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")


class EmployerOfferCreateSerializer(_StrictInputSerializer):
    salary_amount = serializers.IntegerField(min_value=1)
    salary_currency = serializers.CharField(required=False, max_length=3, default="NPR")
    salary_period = serializers.ChoiceField(choices=SalaryPeriod.choices, default=SalaryPeriod.MONTHLY)
    start_date = serializers.DateField(required=False, allow_null=True, default=None)
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    terms_summary = serializers.CharField(required=False, allow_blank=True, max_length=3000, default="")


class EmployerOfferWithdrawSerializer(_StrictInputSerializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class EmployerApplicationJobSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    title = serializers.CharField(read_only=True)
    slug = serializers.SlugField(read_only=True)
    status = serializers.CharField(read_only=True)
    organization_id = serializers.UUIDField(read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)


class EmployerApplicationDocumentMetadataSerializer(serializers.ModelSerializer):
    """CV availability metadata only (never exposes storage_key, R2 credentials, or signed URLs)."""

    has_active_consent = serializers.BooleanField(read_only=True)
    is_download_eligible = serializers.SerializerMethodField()

    class Meta:
        model = ApplicationDocument
        fields = [
            "id",
            "original_filename",
            "file_extension",
            "mime_type",
            "file_size_bytes",
            "selected_at",
            "consent_granted",
            "consent_revoked",
            "consent_revoked_at",
            "has_active_consent",
            "is_download_eligible",
        ]
        read_only_fields = fields

    def get_is_download_eligible(self, obj: ApplicationDocument) -> bool:
        role = self.context.get("membership_role")
        if role == MembershipRole.VIEWER:
            return False
        app = obj.application
        if app.status in CV_INELIGIBLE_APPLICATION_STATUSES:
            return False
        if app.job.status not in CV_ELIGIBLE_JOB_STATUSES:
            return False
        return bool(obj.has_active_consent and obj.is_document_integrity_valid())


class EmployerApplicationHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    reason = serializers.SerializerMethodField()

    class Meta:
        model = ApplicationStatusHistory
        fields = [
            "id",
            "from_status",
            "to_status",
            "actor_name",
            "actor_role",
            "reason",
            "created_at",
        ]
        read_only_fields = fields

    def get_actor_name(self, obj: ApplicationStatusHistory) -> str:
        return obj.actor.full_name if obj.actor_id and obj.actor else "System"

    def get_reason(self, obj: ApplicationStatusHistory) -> str:
        # Founder decision: VIEWER must not receive application rejection reasons
        if (
            self.context.get("membership_role") == MembershipRole.VIEWER
            and obj.to_status == ApplicationStatus.REJECTED
        ):
            return ""
        return obj.reason


class EmployerInternalNoteSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = ApplicationInternalNote
        fields = [
            "id",
            "application_id",
            "author_name",
            "author_role",
            "body",
            "created_at",
        ]
        read_only_fields = fields

    def get_author_name(self, obj: ApplicationInternalNote) -> str:
        return obj.author.full_name if obj.author_id and obj.author else "Former Member"


class EmployerInterviewSerializer(serializers.ModelSerializer):
    organizer_name = serializers.SerializerMethodField()

    class Meta:
        model = ApplicationInterview
        fields = [
            "id",
            "application_id",
            "stage_name",
            "mode",
            "scheduled_start",
            "scheduled_end",
            "timezone_name",
            "location_or_instructions",
            "status",
            "outcome",
            "internal_feedback",
            "organizer_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_organizer_name(self, obj: ApplicationInterview) -> str:
        return obj.organizer.full_name if obj.organizer_id and obj.organizer else "Team Member"

    def to_representation(self, instance: ApplicationInterview) -> dict[str, object]:
        data = super().to_representation(instance)
        # Founder decision: VIEWER must not receive internal interview feedback
        if self.context.get("membership_role") == MembershipRole.VIEWER:
            data.pop("internal_feedback", None)
        return data


class EmployerOfferSerializer(serializers.ModelSerializer):
    class Meta:
        model = ApplicationOffer
        fields = [
            "id",
            "application_id",
            "status",
            "salary_currency",
            "salary_amount",
            "salary_period",
            "start_date",
            "expires_at",
            "terms_summary",
            "issued_at",
            "responded_at",
            "withdrawn_at",
            "response_note",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


def _safe_candidate_snapshot(obj: JobApplication, membership_role: str | None) -> dict[str, object]:
    snap = dict(obj.candidate_snapshot or {})
    if membership_role == MembershipRole.VIEWER:
        # Mask direct personal contact email for read-only VIEWER role
        snap.pop("email", None)
    return snap


class EmployerApplicationListSerializer(serializers.ModelSerializer):
    job = EmployerApplicationJobSerializer(read_only=True)
    candidate_snapshot = serializers.SerializerMethodField()
    has_cv_attached = serializers.SerializerMethodField()
    has_active_cv_consent = serializers.SerializerMethodField()

    class Meta:
        model = JobApplication
        fields = [
            "id",
            "status",
            "submitted_at",
            "last_status_changed_at",
            "candidate_snapshot",
            "has_cv_attached",
            "has_active_cv_consent",
            "job",
        ]
        read_only_fields = fields

    def _get_selected_doc(self, obj: JobApplication) -> ApplicationDocument | None:
        try:
            return obj.selected_document
        except ApplicationDocument.DoesNotExist:
            return None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_candidate_snapshot(self, obj: JobApplication) -> dict[str, object]:
        return _safe_candidate_snapshot(obj, self.context.get("membership_role"))

    def get_has_cv_attached(self, obj: JobApplication) -> bool:
        return self._get_selected_doc(obj) is not None

    def get_has_active_cv_consent(self, obj: JobApplication) -> bool:
        doc = self._get_selected_doc(obj)
        return bool(doc and doc.has_active_consent)


class EmployerApplicationDetailSerializer(EmployerApplicationListSerializer):
    selected_document = serializers.SerializerMethodField()
    history = serializers.SerializerMethodField()
    interviews = serializers.SerializerMethodField()
    offers = serializers.SerializerMethodField()

    class Meta(EmployerApplicationListSerializer.Meta):
        fields = [
            *EmployerApplicationListSerializer.Meta.fields,
            "cover_letter",
            "reviewed_at",
            "shortlisted_at",
            "hired_at",
            "rejected_at",
            "withdrawn_at",
            "rejection_reason",
            "selected_document",
            "history",
            "interviews",
            "offers",
        ]
        read_only_fields = fields

    @extend_schema_field(EmployerApplicationDocumentMetadataSerializer(allow_null=True))
    def get_selected_document(self, obj: JobApplication) -> dict[str, object] | None:
        doc = self._get_selected_doc(obj)
        if doc is None:
            return None
        return EmployerApplicationDocumentMetadataSerializer(doc, context=self.context).data

    @extend_schema_field(EmployerApplicationHistorySerializer(many=True))
    def get_history(self, obj: JobApplication) -> list[dict[str, object]]:
        items = obj.status_history.select_related("actor").order_by("created_at")
        return EmployerApplicationHistorySerializer(items, many=True, context=self.context).data

    @extend_schema_field(EmployerInterviewSerializer(many=True))
    def get_interviews(self, obj: JobApplication) -> list[dict[str, object]]:
        items = obj.interviews.select_related("organizer").order_by("scheduled_start")
        return EmployerInterviewSerializer(items, many=True, context=self.context).data

    @extend_schema_field(EmployerOfferSerializer(many=True))
    def get_offers(self, obj: JobApplication) -> list[dict[str, object]]:
        role = self.context.get("membership_role")
        qs = obj.offers.order_by("-created_at")
        if role not in OFFER_MANAGER_ROLES:
            qs = qs.exclude(status=OfferStatus.DRAFT)
        return EmployerOfferSerializer(qs, many=True).data

    def to_representation(self, instance: JobApplication) -> dict[str, object]:
        data = super().to_representation(instance)
        # Founder decision: VIEWER must not receive application rejection reasons
        if self.context.get("membership_role") == MembershipRole.VIEWER:
            data.pop("rejection_reason", None)
        return data


class EmployerCvDownloadResponseSerializer(serializers.Serializer):
    download_url = serializers.URLField(read_only=True)
    expires_in = serializers.IntegerField(read_only=True)
    filename = serializers.CharField(read_only=True)
    mime_type = serializers.CharField(read_only=True)
    access_log_id = serializers.UUIDField(read_only=True)

