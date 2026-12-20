"""Superadmin-only serializers for employer organization moderation and audit logs."""
from rest_framework import serializers

from apps.employers.models import EmployerOrganization, EmployerOrganizationAuditLog
from apps.employers.services import MIN_MODERATION_REASON_LENGTH


class AdminEmployerAuditLogSerializer(serializers.ModelSerializer):
    organization_id = serializers.UUIDField(read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    actor_email = serializers.EmailField(source="actor.email", read_only=True)

    class Meta:
        model = EmployerOrganizationAuditLog
        fields = [
            "id",
            "organization_id",
            "organization_name",
            "action",
            "from_status",
            "to_status",
            "actor_email",
            "reason",
            "created_at",
        ]
        read_only_fields = fields


class AdminEmployerOrganizationListSerializer(serializers.ModelSerializer):
    verified_by_email = serializers.EmailField(
        source="verified_by.email", read_only=True, default=None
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
            "website",
            "headquarters_location",
            "verification_status",
            "verified_at",
            "verified_by_email",
            "suspended_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class AdminEmployerOrganizationDetailSerializer(AdminEmployerOrganizationListSerializer):
    audit_logs = serializers.SerializerMethodField()

    class Meta(AdminEmployerOrganizationListSerializer.Meta):
        fields = [
            *AdminEmployerOrganizationListSerializer.Meta.fields,
            "description",
            "contact_email",
            "contact_phone",
            "rejection_reason",
            "suspension_reason",
            "suspended_from_status",
            "audit_logs",
        ]
        read_only_fields = fields

    def get_audit_logs(self, obj: EmployerOrganization) -> list[dict]:
        recent_logs = getattr(obj, "prefetched_recent_audit_logs", None)
        if recent_logs is None:
            recent_logs = list(
                obj.audit_logs.select_related("organization", "actor").order_by("-created_at")[:25]
            )
        return AdminEmployerAuditLogSerializer(recent_logs, many=True).data


class AdminModerationOptionalReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(
        required=False, allow_blank=True, max_length=1000, default=""
    )


class AdminModerationRequiredReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(
        required=True,
        allow_blank=False,
        min_length=MIN_MODERATION_REASON_LENGTH,
        max_length=1000,
    )

    def validate_reason(self, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if len(cleaned) < MIN_MODERATION_REASON_LENGTH:
            raise serializers.ValidationError(
                f"A reason of at least {MIN_MODERATION_REASON_LENGTH} characters is required."
            )
        return cleaned

