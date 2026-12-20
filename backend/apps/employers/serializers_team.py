"""Serializers for employer team management, invitations, and membership audit logs."""
from rest_framework import serializers

from apps.employers.models import (
    EmployerInvitation,
    EmployerMembership,
    EmployerMembershipAuditLog,
    MembershipRole,
)


class TeamMemberSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source="user.id", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    full_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = EmployerMembership
        fields = [
            "id",
            "user_id",
            "email",
            "full_name",
            "role",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class TeamMemberRoleUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=MembershipRole.choices)


class EmployerInvitationSerializer(serializers.ModelSerializer):
    invited_by_email = serializers.EmailField(source="invited_by.email", read_only=True)
    accepted_by_email = serializers.EmailField(
        source="accepted_by.email", read_only=True, default=None
    )

    class Meta:
        model = EmployerInvitation
        fields = [
            "id",
            "organization_id",
            "invited_email",
            "role",
            "status",
            "invited_by_email",
            "accepted_by_email",
            "expires_at",
            "accepted_at",
            "revoked_at",
            "last_sent_at",
            "resend_count",
            "created_at",
        ]
        read_only_fields = fields


class EmployerInvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    role = serializers.ChoiceField(choices=MembershipRole.choices)


class EmployerInvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=16, max_length=256, trim_whitespace=True)


class EmployerMembershipAuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True)

    class Meta:
        model = EmployerMembershipAuditLog
        fields = [
            "id",
            "organization_id",
            "action",
            "actor_email",
            "target_email",
            "from_role",
            "to_role",
            "reason",
            "created_at",
        ]
        read_only_fields = fields

