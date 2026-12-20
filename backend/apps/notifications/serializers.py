"""Strict allowlisted DRF serializers for user notification preferences."""
from __future__ import annotations

from drf_spectacular.utils import OpenApiTypes, extend_schema_field
from rest_framework import serializers

from apps.notifications.models import NotificationPreference


@extend_schema_field(OpenApiTypes.BOOL)
class StrictBooleanField(serializers.Field):
    """Accepts only genuine JSON booleans (True/False); rejects strings, ints (0/1), and null."""

    def to_internal_value(self, data: object) -> bool:
        if type(data) is not bool:
            raise serializers.ValidationError("Must be a valid boolean (true or false).")
        return data

    def to_representation(self, value: object) -> bool:
        return bool(value)


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    """Read representation of the authenticated user's optional notification preferences."""

    class Meta:
        model = NotificationPreference
        fields = [
            "email_new_applications",
            "email_application_updates",
        ]
        read_only_fields = fields


class NotificationPreferenceUpdateSerializer(serializers.Serializer):
    """Strict PATCH serializer allowing only optional boolean preference fields."""

    email_new_applications = StrictBooleanField(required=False)
    email_application_updates = StrictBooleanField(required=False)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if not isinstance(self.initial_data, dict):
            raise serializers.ValidationError({"non_field_errors": ["Expected a JSON object."]})

        unknown = sorted(set(self.initial_data.keys()) - set(self.fields.keys()))
        if unknown:
            raise serializers.ValidationError(
                {field: ["This field is not allowed."] for field in unknown}
            )

        if not attrs:
            raise serializers.ValidationError(
                {"non_field_errors": ["At least one preference field must be provided."]}
            )

        return attrs

