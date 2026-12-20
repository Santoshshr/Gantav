"""Serializers for owner-only job seeker profile and structured career-history endpoints."""
from __future__ import annotations

from datetime import date

from django.utils import timezone
from rest_framework import serializers

from apps.candidates.models import (
    ALLOWED_EMPLOYMENT_TYPES,
    CandidateEducation,
    CandidateExperience,
    CandidateSkill,
    JobSeekerProfile,
    SkillProficiency,
)
from apps.candidates.services import (
    MIN_HISTORY_DATE,
    CandidateDomainError,
    normalize_and_validate_phone_number,
)
from apps.jobs.models import EducationLevel, EmploymentType, SalaryPeriod
from apps.jobs.serializers import SkillSerializer

MAX_POSITIVE_INT4 = 2147483647
ALLOWED_CANDIDATE_EDUCATION_LEVELS = [
    (value, label) for value, label in EducationLevel.choices if value != EducationLevel.NONE
]


class _StrictInputMixin:
    """Rejects unexpected, read-only, or spoofed fields in write payloads."""

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if isinstance(self.initial_data, dict):
            allowed = {
                name for name, field in self.fields.items() if not getattr(field, "read_only", False)
            }
            unknown = sorted(set(self.initial_data.keys()) - allowed)
            if unknown:
                raise serializers.ValidationError(
                    {field: ["This field is not allowed."] for field in unknown}
                )
        return super().validate(attrs)  # type: ignore[misc]


def _validate_history_dates(
    *,
    start_date: date | None,
    end_date: date | None,
    is_current: bool,
) -> None:
    today = timezone.localdate()
    errors: dict[str, list[str]] = {}

    if start_date is None:
        errors["start_date"] = ["Start date is required."]
    else:
        if start_date < MIN_HISTORY_DATE:
            errors["start_date"] = [f"Start date cannot be earlier than {MIN_HISTORY_DATE.isoformat()}."]
        elif start_date > today:
            errors["start_date"] = ["Start date cannot be in the future."]

    if is_current:
        if end_date is not None:
            errors["end_date"] = ["End date must be empty when marked as current."]
    else:
        if end_date is None:
            errors["end_date"] = ["End date is required when not marked as current."]
        else:
            if end_date > today:
                errors["end_date"] = ["End date cannot be in the future."]
            elif start_date is not None and end_date < start_date:
                errors["end_date"] = ["End date cannot be earlier than start date."]

    if errors:
        raise serializers.ValidationError(errors)


class CandidateSkillSerializer(serializers.ModelSerializer):
    skill = SkillSerializer(read_only=True)

    class Meta:
        model = CandidateSkill
        fields = [
            "id",
            "skill",
            "proficiency",
            "years_experience",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class CandidateSkillCreateSerializer(_StrictInputMixin, serializers.Serializer):
    skill_id = serializers.UUIDField(required=True)
    proficiency = serializers.ChoiceField(
        choices=SkillProficiency.choices,
        required=False,
        allow_blank=True,
        default="",
    )
    years_experience = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=50,
        default=None,
    )


class CandidateSkillUpdateSerializer(_StrictInputMixin, serializers.Serializer):
    proficiency = serializers.ChoiceField(
        choices=SkillProficiency.choices,
        required=False,
        allow_blank=True,
    )
    years_experience = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=50,
    )


class SkillSuggestionCreateSerializer(_StrictInputMixin, serializers.Serializer):
    proposed_name = serializers.CharField(required=True, min_length=2, max_length=80)


class CandidateEducationSerializer(serializers.ModelSerializer):
    class Meta:
        model = CandidateEducation
        fields = [
            "id",
            "institution",
            "education_level",
            "degree_title",
            "field_of_study",
            "start_date",
            "end_date",
            "is_current",
            "grade_or_score",
            "description",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class CandidateEducationWriteSerializer(_StrictInputMixin, serializers.ModelSerializer):
    education_level = serializers.ChoiceField(
        choices=ALLOWED_CANDIDATE_EDUCATION_LEVELS,
        required=False,
        allow_blank=True,
        default="",
    )

    class Meta:
        model = CandidateEducation
        fields = [
            "institution",
            "education_level",
            "degree_title",
            "field_of_study",
            "start_date",
            "end_date",
            "is_current",
            "grade_or_score",
            "description",
        ]

    def validate_institution(self, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < 2:
            raise serializers.ValidationError("Institution must be at least 2 characters.")
        return cleaned

    def validate_degree_title(self, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < 2:
            raise serializers.ValidationError("Degree title must be at least 2 characters.")
        return cleaned

    def validate_field_of_study(self, value: str) -> str:
        return " ".join(value.strip().split())

    def validate_grade_or_score(self, value: str) -> str:
        return " ".join(value.strip().split())

    def validate_description(self, value: str) -> str:
        return value.strip()

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        attrs = super().validate(attrs)
        start_date = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end_date = attrs.get("end_date", getattr(self.instance, "end_date", None))
        is_current = bool(attrs.get("is_current", getattr(self.instance, "is_current", False)))
        _validate_history_dates(
            start_date=start_date,  # type: ignore[arg-type]
            end_date=end_date,  # type: ignore[arg-type]
            is_current=is_current,
        )
        return attrs


class CandidateExperienceSerializer(serializers.ModelSerializer):
    class Meta:
        model = CandidateExperience
        fields = [
            "id",
            "company_name",
            "job_title",
            "employment_type",
            "location",
            "start_date",
            "end_date",
            "is_current",
            "description",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class CandidateExperienceWriteSerializer(_StrictInputMixin, serializers.ModelSerializer):
    employment_type = serializers.ChoiceField(
        choices=EmploymentType.choices,
        required=False,
        allow_blank=True,
        default="",
    )

    class Meta:
        model = CandidateExperience
        fields = [
            "company_name",
            "job_title",
            "employment_type",
            "location",
            "start_date",
            "end_date",
            "is_current",
            "description",
        ]

    def validate_company_name(self, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < 2:
            raise serializers.ValidationError("Company name must be at least 2 characters.")
        return cleaned

    def validate_job_title(self, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < 2:
            raise serializers.ValidationError("Job title must be at least 2 characters.")
        return cleaned

    def validate_location(self, value: str) -> str:
        return " ".join(value.strip().split())

    def validate_description(self, value: str) -> str:
        return value.strip()

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        attrs = super().validate(attrs)
        start_date = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end_date = attrs.get("end_date", getattr(self.instance, "end_date", None))
        is_current = bool(attrs.get("is_current", getattr(self.instance, "is_current", False)))
        _validate_history_dates(
            start_date=start_date,  # type: ignore[arg-type]
            end_date=end_date,  # type: ignore[arg-type]
            is_current=is_current,
        )
        return attrs


class JobSeekerProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    role = serializers.CharField(source="user.role", read_only=True)
    is_email_verified = serializers.BooleanField(source="user.is_email_verified", read_only=True)
    phone_number = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=32,
        trim_whitespace=False,
    )
    expected_salary_amount = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        max_value=MAX_POSITIVE_INT4,
    )
    expected_salary_period = serializers.ChoiceField(
        choices=SalaryPeriod.choices,
        required=False,
        allow_blank=True,
    )
    skills = CandidateSkillSerializer(source="candidate_skills", many=True, read_only=True)
    education = CandidateEducationSerializer(source="educations", many=True, read_only=True)
    experience = CandidateExperienceSerializer(source="experiences", many=True, read_only=True)

    class Meta:
        model = JobSeekerProfile
        fields = [
            "id",
            "email",
            "role",
            "is_email_verified",
            "full_name",
            "headline",
            "summary",
            "current_location",
            "preferred_work_locations",
            "experience_level",
            "employment_preference",
            "preferred_employment_types",
            "phone_number",
            "is_phone_verified",
            "expected_salary_currency",
            "expected_salary_amount",
            "expected_salary_period",
            "skills",
            "education",
            "experience",
            "profile_completion",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "email",
            "role",
            "is_email_verified",
            "is_phone_verified",
            "expected_salary_currency",
            "skills",
            "education",
            "experience",
            "profile_completion",
            "created_at",
            "updated_at",
        ]

    def validate_full_name(self, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise serializers.ValidationError("Full name must be at least 2 characters.")
        return cleaned

    def validate_phone_number(self, value: str | None) -> str:
        try:
            return normalize_and_validate_phone_number(value)
        except CandidateDomainError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_preferred_work_locations(self, value: object) -> list[str]:
        if not isinstance(value, list):
            raise serializers.ValidationError("Preferred work locations must be a list of strings.")
        cleaned: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise serializers.ValidationError("Each location must be a string.")
            loc = item.strip()
            if loc and len(loc) <= 100 and loc not in cleaned:
                cleaned.append(loc)
        if len(cleaned) > 10:
            raise serializers.ValidationError("You can select up to 10 preferred locations.")
        return cleaned

    def validate_preferred_employment_types(self, value: object) -> list[str]:
        if not isinstance(value, list):
            raise serializers.ValidationError("Preferred employment types must be a list.")
        cleaned: list[str] = []
        for item in value:
            if not isinstance(item, str) or item not in ALLOWED_EMPLOYMENT_TYPES:
                raise serializers.ValidationError(
                    f"Invalid employment type '{item}'. Allowed: {', '.join(ALLOWED_EMPLOYMENT_TYPES)}."
                )
            if item not in cleaned:
                cleaned.append(item)
        return cleaned

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if isinstance(self.initial_data, dict):
            unknown = sorted(set(self.initial_data.keys()) - set(self.fields.keys()))
            forbidden_overrides = sorted(
                {"is_phone_verified", "expected_salary_currency"} & set(self.initial_data.keys())
            )
            rejected = sorted(set(unknown) | set(forbidden_overrides))
            if rejected:
                raise serializers.ValidationError(
                    {field: ["This field is not allowed."] for field in rejected}
                )
        attrs = super().validate(attrs)
        amount = attrs.get("expected_salary_amount", getattr(self.instance, "expected_salary_amount", None))
        period = attrs.get("expected_salary_period", getattr(self.instance, "expected_salary_period", ""))
        if amount is None and period:
            raise serializers.ValidationError(
                {"expected_salary_period": "Salary period must be empty when expected salary amount is not set."}
            )
        if amount is not None and not period:
            raise serializers.ValidationError(
                {"expected_salary_period": "Salary period is required when expected salary amount is provided."}
            )
        return attrs

    def update(self, instance: JobSeekerProfile, validated_data: dict[str, object]) -> JobSeekerProfile:
        if "phone_number" in validated_data:
            # Explicit defense in depth: stored contact phone is always unverified in Phase 7.1.4.
            validated_data["is_phone_verified"] = False
        updated = super().update(instance, validated_data)
        if "full_name" in validated_data and updated.user.full_name != updated.full_name:
            updated.user.full_name = updated.full_name
            updated.user.save(update_fields=["full_name", "updated_at"])
        return updated
