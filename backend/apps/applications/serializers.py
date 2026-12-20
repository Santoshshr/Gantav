"""Strict, allowlisted DRF serializers for candidate-facing application APIs."""
from __future__ import annotations

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.applications.constants import DEFAULT_CV_CONSENT_VERSION, ApplicationStatus
from apps.applications.models import (
    ApplicationDocument,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationStatusHistory,
    JobApplication,
)

STATUS_DESCRIPTIONS: dict[str, str] = {
    ApplicationStatus.SUBMITTED: "Application submitted.",
    ApplicationStatus.UNDER_REVIEW: "Application is under review by the employer.",
    ApplicationStatus.SHORTLISTED: "Application has been shortlisted.",
    ApplicationStatus.INTERVIEW: "Application moved to the interview stage.",
    ApplicationStatus.OFFERED: "An employment offer has been extended.",
    ApplicationStatus.HIRED: "Candidate hired for this position.",
    ApplicationStatus.REJECTED: "Application was not selected to move forward.",
    ApplicationStatus.WITHDRAWN: "Application was withdrawn by the candidate.",
}


class _StrictInputSerializer(serializers.Serializer):
    """Rejects unexpected or spoofed fields (e.g., candidate_id, user_id, status, organization_id)."""

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if isinstance(self.initial_data, dict):
            unknown = sorted(set(self.initial_data.keys()) - set(self.fields.keys()))
            if unknown:
                raise serializers.ValidationError(
                    {field: ["This field is not allowed."] for field in unknown}
                )
        return super().validate(attrs)


class ApplicationCreateSerializer(_StrictInputSerializer):
    """Candidate application submission payload. Candidate identity is never accepted from client."""

    job_id = serializers.UUIDField(required=True)
    document_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    cv_consent_accepted = serializers.BooleanField(required=False, default=False)
    consent_version = serializers.CharField(
        required=False,
        max_length=32,
        default=DEFAULT_CV_CONSENT_VERSION,
        allow_blank=False,
    )
    cover_letter = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=5000,
        default="",
    )
    idempotency_key = serializers.UUIDField(required=False, allow_null=True, default=None)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        attrs = super().validate(attrs)
        if attrs.get("document_id") is not None and not attrs.get("cv_consent_accepted"):
            raise serializers.ValidationError(
                {
                    "cv_consent_accepted": [
                        "Explicit CV-sharing consent is required when attaching a CV document."
                    ]
                }
            )
        return attrs


class ApplicationWithdrawSerializer(_StrictInputSerializer):
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=500,
        default="",
    )


class ApplicationOfferRespondSerializer(_StrictInputSerializer):
    """Strict candidate offer accept/decline payload."""

    accept = serializers.BooleanField(required=True)
    response_note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=1000,
        default="",
    )

    def validate_accept(self, value: bool) -> bool:
        if isinstance(self.initial_data, dict) and not isinstance(self.initial_data.get("accept"), bool):
            raise serializers.ValidationError("This field must be a JSON boolean (true or false).")
        return value


class RevokeCvConsentSerializer(_StrictInputSerializer):
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        default="",
    )


class CandidateApplicationJobSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    title = serializers.CharField(read_only=True)
    slug = serializers.SlugField(read_only=True)
    status = serializers.CharField(read_only=True)
    workplace_type = serializers.CharField(read_only=True)
    employment_type = serializers.CharField(read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    organization_slug = serializers.CharField(source="organization.slug", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)
    category_slug = serializers.CharField(source="category.slug", read_only=True)


class CandidateApplicationDocumentSerializer(serializers.ModelSerializer):
    """Candidate-safe CV metadata snapshot (never exposes storage keys or presigned URLs)."""

    has_active_consent = serializers.BooleanField(read_only=True)

    class Meta:
        model = ApplicationDocument
        fields = [
            "id",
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
            "has_active_consent",
        ]
        read_only_fields = fields


class CandidateApplicationHistorySerializer(serializers.ModelSerializer):
    """Candidate-safe application status timeline (excludes internal actors, org IDs, correlation IDs)."""

    description = serializers.SerializerMethodField()

    class Meta:
        model = ApplicationStatusHistory
        fields = [
            "id",
            "from_status",
            "to_status",
            "created_at",
            "reason",
            "description",
        ]
        read_only_fields = fields

    def get_description(self, obj: ApplicationStatusHistory) -> str:
        return STATUS_DESCRIPTIONS.get(obj.to_status, f"Status updated to {obj.to_status}.")


class CandidateApplicationInterviewSummarySerializer(serializers.ModelSerializer):
    """Candidate-safe interview summary (strictly excludes internal_feedback, outcome, organizer)."""

    class Meta:
        model = ApplicationInterview
        fields = [
            "id",
            "stage_name",
            "mode",
            "scheduled_start",
            "scheduled_end",
            "timezone_name",
            "location_or_instructions",
            "status",
            "updated_at",
        ]
        read_only_fields = fields


class CandidateApplicationOfferSummarySerializer(serializers.ModelSerializer):
    """Candidate-visible summary for non-DRAFT formal employment offers."""

    class Meta:
        model = ApplicationOffer
        fields = [
            "id",
            "status",
            "salary_currency",
            "salary_amount",
            "salary_period",
            "start_date",
            "expires_at",
            "terms_summary",
            "issued_at",
            "responded_at",
            "response_note",
        ]
        read_only_fields = fields


class CandidateApplicationListSerializer(serializers.ModelSerializer):
    """Paginated candidate application summary (zero internal employer data)."""

    job = CandidateApplicationJobSummarySerializer(read_only=True)
    is_terminal = serializers.BooleanField(read_only=True)
    has_cv_attached = serializers.SerializerMethodField()
    has_active_cv_consent = serializers.SerializerMethodField()

    class Meta:
        model = JobApplication
        fields = [
            "id",
            "status",
            "is_terminal",
            "submitted_at",
            "last_status_changed_at",
            "withdrawn_at",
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

    def get_has_cv_attached(self, obj: JobApplication) -> bool:
        return self._get_selected_doc(obj) is not None

    def get_has_active_cv_consent(self, obj: JobApplication) -> bool:
        doc = self._get_selected_doc(obj)
        return bool(doc and doc.has_active_consent)


class CandidateApplicationDetailSerializer(CandidateApplicationListSerializer):
    """Candidate-safe application detail excluding internal notes and employer-only feedback."""

    selected_document = serializers.SerializerMethodField()
    history = serializers.SerializerMethodField()
    interviews = serializers.SerializerMethodField()
    offers = serializers.SerializerMethodField()

    class Meta(CandidateApplicationListSerializer.Meta):
        fields = [
            *CandidateApplicationListSerializer.Meta.fields,
            "cover_letter",
            "reviewed_at",
            "shortlisted_at",
            "hired_at",
            "rejected_at",
            "withdrawal_reason",
            "selected_document",
            "history",
            "interviews",
            "offers",
        ]
        read_only_fields = fields

    @extend_schema_field(CandidateApplicationDocumentSerializer(allow_null=True))
    def get_selected_document(self, obj: JobApplication) -> dict[str, object] | None:
        doc = self._get_selected_doc(obj)
        if doc is None:
            return None
        return CandidateApplicationDocumentSerializer(doc).data

    @extend_schema_field(CandidateApplicationHistorySerializer(many=True))
    def get_history(self, obj: JobApplication) -> list[dict[str, object]]:
        items = getattr(obj, "candidate_visible_history", None)
        if items is None:
            items = obj.status_history.filter(is_candidate_visible=True).order_by("created_at")
        return CandidateApplicationHistorySerializer(items, many=True).data

    @extend_schema_field(CandidateApplicationInterviewSummarySerializer(many=True))
    def get_interviews(self, obj: JobApplication) -> list[dict[str, object]]:
        items = getattr(obj, "candidate_visible_interviews", None)
        if items is None:
            items = obj.interviews.order_by("scheduled_start", "created_at", "id")
        return CandidateApplicationInterviewSummarySerializer(items, many=True).data

    @extend_schema_field(CandidateApplicationOfferSummarySerializer(many=True))
    def get_offers(self, obj: JobApplication) -> list[dict[str, object]]:
        items = getattr(obj, "candidate_visible_offers", None)
        if items is None:
            items = obj.offers.exclude(status="DRAFT").order_by("-created_at")
        return CandidateApplicationOfferSummarySerializer(items, many=True).data


class RevokeCvConsentResponseSerializer(serializers.Serializer):
    application_id = serializers.UUIDField(read_only=True)
    consent_revoked = serializers.BooleanField(read_only=True)
    consent_revoked_at = serializers.DateTimeField(read_only=True, allow_null=True)
    already_revoked = serializers.BooleanField(read_only=True)
    detail = serializers.CharField(read_only=True)


class CandidateApplicationOfferRespondResponseSerializer(serializers.Serializer):
    application_id = serializers.UUIDField(read_only=True)
    application_status = serializers.CharField(read_only=True)
    offer = CandidateApplicationOfferSummarySerializer(read_only=True)
    responded_at = serializers.DateTimeField(read_only=True, allow_null=True)
    detail = serializers.CharField(read_only=True)
