"""Serializers for employer organization profile and verification resubmission endpoints."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from rest_framework import serializers

from apps.employers.models import EmployerOrganization
from apps.employers.services import EmployerDomainError, update_organization_profile

_HTTP_URL_VALIDATOR = URLValidator(schemes=["http", "https"])


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


class EmployerOrganizationSerializer(serializers.ModelSerializer):
    membership_role = serializers.SerializerMethodField()
    registration_number = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=80,
        trim_whitespace=False,
    )
    website = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=300,
        trim_whitespace=False,
    )
    contact_phone = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=32,
        trim_whitespace=False,
    )

    class Meta:
        model = EmployerOrganization
        fields = [
            "id",
            "name",
            "slug",
            "legal_name",
            "registration_number",
            "industry",
            "description",
            "website",
            "contact_email",
            "contact_phone",
            "headquarters_location",
            "verification_status",
            "verified_at",
            "rejection_reason",
            "suspended_at",
            "suspension_reason",
            "membership_role",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "slug",
            "verification_status",
            "verified_at",
            "rejection_reason",
            "suspended_at",
            "suspension_reason",
            "membership_role",
            "created_at",
            "updated_at",
        ]

    def get_membership_role(self, obj: EmployerOrganization) -> str | None:
        membership = self.context.get("membership")
        return membership.role if membership else None

    def validate_name(self, value: str) -> str:
        if _has_control_chars(value):
            raise serializers.ValidationError("Organization name contains disallowed control characters.")
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise serializers.ValidationError("Organization name must be at least 2 characters.")
        return cleaned

    def validate_legal_name(self, value: str) -> str:
        if _has_control_chars(value) or any(ch in "<>" for ch in value):
            raise serializers.ValidationError("Legal business name contains disallowed characters.")
        return " ".join(value.strip().split())

    def validate_registration_number(self, value: str) -> str:
        if _has_control_chars(value) or any(ch in "<>" for ch in value):
            raise serializers.ValidationError("Registration number contains disallowed characters.")
        cleaned = " ".join(value.strip().split())
        if len(cleaned) > 80:
            raise serializers.ValidationError("Registration number must be at most 80 characters.")
        return cleaned

    def validate_website(self, value: str) -> str:
        if _has_control_chars(value):
            raise serializers.ValidationError("Website URL contains disallowed control characters.")
        cleaned = value.strip()
        if not cleaned:
            return ""
        try:
            _HTTP_URL_VALIDATOR(cleaned)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                "Enter a valid http:// or https:// website URL."
            ) from exc
        return cleaned

    def validate_contact_phone(self, value: str) -> str:
        if _has_control_chars(value) or any(ch in "<>" for ch in value):
            raise serializers.ValidationError("Contact phone contains disallowed characters.")
        cleaned = value.strip()
        if len(cleaned) > 32:
            raise serializers.ValidationError("Contact phone must be at most 32 characters.")
        return cleaned

    def update(
        self,
        instance: EmployerOrganization,
        validated_data: dict[str, object],
    ) -> EmployerOrganization:
        try:
            return update_organization_profile(
                organization_id=instance.id,
                validated_data=validated_data,
            )
        except EmployerDomainError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc


class EmployerVerificationResubmitSerializer(serializers.Serializer):
    note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=500,
        default="",
        trim_whitespace=False,
    )

    def validate_note(self, value: str) -> str:
        if _has_control_chars(value) or any(ch in "<>" for ch in value):
            raise serializers.ValidationError("Note contains disallowed characters.")
        return " ".join(value.strip().split())


