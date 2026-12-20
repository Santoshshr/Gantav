"""Strictly separated public, employer, and moderation serializers for jobs."""
from drf_spectacular.utils import OpenApiTypes, extend_schema_field
from rest_framework import serializers

from apps.employers.models import EmployerOrganization
from apps.jobs.models import (
    JobCategory,
    JobPosting,
    JobStatusHistory,
    SalaryVisibility,
    Skill,
    SkillSuggestion,
)
from apps.locations.models import District, Municipality, Province


class JobCategorySerializer(serializers.ModelSerializer):
    published_jobs_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = JobCategory
        fields = ["id", "name", "slug", "description", "published_jobs_count"]
        read_only_fields = fields


class SkillSerializer(serializers.ModelSerializer):
    class Meta:
        model = Skill
        fields = ["id", "name", "slug"]
        read_only_fields = fields


class SkillSuggestionSerializer(serializers.ModelSerializer):
    approved_skill = SkillSerializer(read_only=True)

    class Meta:
        model = SkillSuggestion
        fields = [
            "id",
            "proposed_name",
            "status",
            "rejection_reason",
            "approved_skill",
            "created_at",
            "reviewed_at",
        ]
        read_only_fields = fields


class PublicOrganizationSummarySerializer(serializers.ModelSerializer):
    """Strictly public employer summary — never exposes internal contacts or memberships."""

    class Meta:
        model = EmployerOrganization
        fields = ["id", "name", "slug", "industry", "headquarters_location", "verification_status"]
        read_only_fields = fields


class _LocationSummaryMixin:
    @staticmethod
    def _serialize_location(obj: JobPosting) -> dict[str, object]:
        return {
            "province": {"id": str(obj.province.id), "name": obj.province.name, "slug": obj.province.slug}
            if obj.province_id
            else None,
            "district": {"id": str(obj.district.id), "name": obj.district.name, "slug": obj.district.slug}
            if obj.district_id
            else None,
            "municipality": {
                "id": str(obj.municipality.id),
                "name": obj.municipality.name,
                "slug": obj.municipality.slug,
                "municipality_type": obj.municipality.municipality_type,
            }
            if obj.municipality_id
            else None,
            "locality": obj.locality,
        }


class PublicJobListSerializer(serializers.ModelSerializer, _LocationSummaryMixin):
    organization = PublicOrganizationSummarySerializer(read_only=True)
    category = JobCategorySerializer(read_only=True)
    skills = SkillSerializer(many=True, read_only=True)
    location = serializers.SerializerMethodField()
    salary_min = serializers.SerializerMethodField()
    salary_max = serializers.SerializerMethodField()

    class Meta:
        model = JobPosting
        fields = [
            "id",
            "title",
            "slug",
            "summary",
            "organization",
            "category",
            "industry",
            "skills",
            "employment_type",
            "workplace_type",
            "experience_level",
            "vacancies",
            "salary_currency",
            "salary_min",
            "salary_max",
            "salary_period",
            "salary_visibility",
            "location",
            "application_deadline",
            "published_at",
            "is_featured",
            "is_urgent",
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj: JobPosting) -> dict[str, object]:
        return self._serialize_location(obj)

    def get_salary_min(self, obj: JobPosting) -> int | None:
        return obj.salary_min if obj.salary_visibility == SalaryVisibility.SHOW_RANGE else None

    def get_salary_max(self, obj: JobPosting) -> int | None:
        return obj.salary_max if obj.salary_visibility == SalaryVisibility.SHOW_RANGE else None


class PublicJobDetailSerializer(PublicJobListSerializer):
    class Meta(PublicJobListSerializer.Meta):
        fields = PublicJobListSerializer.Meta.fields + [
            "description",
            "responsibilities",
            "requirements",
            "education_level",
            "seo_title",
            "seo_description",
            "views_count",
        ]
        read_only_fields = fields


class JobStatusHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = JobStatusHistory
        fields = ["id", "from_status", "to_status", "reason", "created_at"]
        read_only_fields = fields


class EmployerJobSerializer(serializers.ModelSerializer, _LocationSummaryMixin):
    """Employer-facing read serializer (includes status, rejection_reason, history)."""

    organization_id = serializers.UUIDField(source="organization.id", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    organization_verification_status = serializers.CharField(
        source="organization.verification_status", read_only=True
    )
    category = JobCategorySerializer(read_only=True)
    skills = SkillSerializer(many=True, read_only=True)
    location = serializers.SerializerMethodField()

    class Meta:
        model = JobPosting
        fields = [
            "id",
            "organization_id",
            "organization_name",
            "organization_verification_status",
            "title",
            "slug",
            "summary",
            "description",
            "responsibilities",
            "requirements",
            "category",
            "industry",
            "skills",
            "employment_type",
            "workplace_type",
            "experience_level",
            "education_level",
            "vacancies",
            "salary_currency",
            "salary_min",
            "salary_max",
            "salary_period",
            "salary_visibility",
            "location",
            "status",
            "application_deadline",
            "published_at",
            "expires_at",
            "closed_at",
            "rejection_reason",
            "is_featured",
            "is_urgent",
            "seo_title",
            "seo_description",
            "views_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj: JobPosting) -> dict[str, object]:
        return self._serialize_location(obj)


class EmployerJobWriteSerializer(serializers.ModelSerializer):
    """Strictly whitelisted employer write serializer — never accepts status, org, or promo flags."""

    organization_id = serializers.UUIDField(required=False, write_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        source="category",
        queryset=JobCategory.objects.filter(is_active=True),
    )
    province_id = serializers.PrimaryKeyRelatedField(
        source="province",
        queryset=Province.objects.all(),
        required=False,
        allow_null=True,
    )
    district_id = serializers.PrimaryKeyRelatedField(
        source="district",
        queryset=District.objects.select_related("province").all(),
        required=False,
        allow_null=True,
    )
    municipality_id = serializers.PrimaryKeyRelatedField(
        source="municipality",
        queryset=Municipality.objects.select_related("district", "district__province").all(),
        required=False,
        allow_null=True,
    )
    skills = serializers.ListField(
        child=serializers.CharField(max_length=80),
        required=False,
        max_length=25,
        write_only=True,
    )

    class Meta:
        model = JobPosting
        fields = [
            "organization_id",
            "title",
            "summary",
            "description",
            "responsibilities",
            "requirements",
            "category_id",
            "industry",
            "skills",
            "employment_type",
            "workplace_type",
            "experience_level",
            "education_level",
            "vacancies",
            "salary_currency",
            "salary_min",
            "salary_max",
            "salary_period",
            "salary_visibility",
            "province_id",
            "district_id",
            "municipality_id",
            "locality",
            "application_deadline",
            "seo_title",
            "seo_description",
        ]

    def validate_title(self, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError("Job title must be at least 3 characters.")
        return cleaned

    def validate_vacancies(self, value: int) -> int:
        if value < 1 or value > 500:
            raise serializers.ValidationError("Vacancies must be between 1 and 500.")
        return value

    def validate_salary_currency(self, value: str) -> str:
        code = value.strip().upper()
        if code not in ("NPR", "USD"):
            raise serializers.ValidationError("Supported currencies are NPR and USD.")
        return code

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        salary_min = attrs.get("salary_min", getattr(self.instance, "salary_min", None))
        salary_max = attrs.get("salary_max", getattr(self.instance, "salary_max", None))
        if salary_min is not None and salary_max is not None and salary_max < salary_min:
            raise serializers.ValidationError({"salary_max": "Maximum salary cannot be less than minimum salary."})
        return attrs


class JobModerationActionSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class JobRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=1000)
