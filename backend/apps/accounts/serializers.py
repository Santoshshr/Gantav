"""Serializers for authentication, registration, password, and account views."""
from django.contrib.auth import password_validation
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.accounts.models import User, UserManager
from apps.employers.models import EmployerMembership
from apps.notifications.models import SuppressionReason
from apps.notifications.suppression import get_active_suppression


class OrganizationMembershipSummarySerializer(serializers.ModelSerializer):
    organization_id = serializers.UUIDField(source="organization.id", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    organization_slug = serializers.CharField(source="organization.slug", read_only=True)
    verification_status = serializers.CharField(source="organization.verification_status", read_only=True)

    class Meta:
        model = EmployerMembership
        fields = [
            "organization_id",
            "organization_name",
            "organization_slug",
            "verification_status",
            "role",
            "is_active",
        ]


class EmailDeliveryStatusSerializer(serializers.Serializer):
    """Sanitized email deliverability status for the authenticated user.

    Intentionally exposes ONLY `status` and `recovery_required` (never pending recovery
    metadata, internal suppression reasons, bounce counts, or webhook identifiers) so
    `GET /api/v1/auth/me/` cannot act as an account-enumeration oracle (FD-6).
    """

    status = serializers.ChoiceField(
        choices=["ACTIVE", "TEMPORARILY_SUPPRESSED", "PERMANENTLY_SUPPRESSED"],
        read_only=True,
    )
    recovery_required = serializers.BooleanField(read_only=True)


class UserMeSerializer(serializers.ModelSerializer):
    organizations = serializers.SerializerMethodField()
    email_delivery_status = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "role",
            "account_status",
            "is_email_verified",
            "email_verified_at",
            "last_login",
            "created_at",
            "organizations",
            "email_delivery_status",
        ]
        read_only_fields = fields

    @extend_schema_field(OrganizationMembershipSummarySerializer(many=True))
    def get_organizations(self, obj: User) -> list[dict[str, object]]:
        memberships = (
            EmployerMembership.objects.select_related("organization")
            .filter(user=obj, is_active=True)
            .order_by("created_at")
        )
        return OrganizationMembershipSummarySerializer(memberships, many=True).data

    @extend_schema_field(EmailDeliveryStatusSerializer)
    def get_email_delivery_status(self, obj: User) -> dict[str, object]:
        active_suppression = get_active_suppression(obj.email)
        if active_suppression is None:
            delivery_status = "ACTIVE"
            recovery_required = False
        elif active_suppression.reason == SuppressionReason.REPEATED_SOFT_BOUNCE:
            delivery_status = "TEMPORARILY_SUPPRESSED"
            recovery_required = True
        else:
            delivery_status = "PERMANENTLY_SUPPRESSED"
            recovery_required = True

        return {
            "status": delivery_status,
            "recovery_required": recovery_required,
        }


class EmailChangeRequestSerializer(serializers.Serializer):
    """Strict allowlisted serializer for POST /api/v1/auth/email-change/request/."""

    new_email = serializers.EmailField(max_length=254)
    current_password = serializers.CharField(write_only=True, max_length=128)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if isinstance(self.initial_data, dict):
            unknown = sorted(set(self.initial_data.keys()) - set(self.fields.keys()))
            if unknown:
                raise serializers.ValidationError(
                    {field: ["This field is not allowed."] for field in unknown}
                )
        return attrs


class EmailChangeConfirmSerializer(serializers.Serializer):
    """Strict allowlisted serializer for POST /api/v1/auth/email-change/confirm/."""

    token = serializers.CharField(write_only=True, min_length=16, max_length=256)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if isinstance(self.initial_data, dict):
            unknown = sorted(set(self.initial_data.keys()) - set(self.fields.keys()))
            if unknown:
                raise serializers.ValidationError(
                    {field: ["This field is not allowed."] for field in unknown}
                )
        return attrs


class JobSeekerRegistrationSerializer(serializers.Serializer):
    full_name = serializers.CharField(min_length=2, max_length=150)
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, min_length=10, max_length=128)
    password_confirm = serializers.CharField(write_only=True, min_length=10, max_length=128)
    accept_terms = serializers.BooleanField()

    def validate_email(self, value: str) -> str:
        normalized = UserManager.normalize_email(value)
        if User.objects.filter(email=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_accept_terms(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError("You must accept the Terms of Service and Privacy Policy.")
        return value

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        password = str(attrs.get("password", ""))
        password_confirm = str(attrs.get("password_confirm", ""))
        if password != password_confirm:
            raise serializers.ValidationError({"password_confirm": "Passwords do not match."})
        password_validation.validate_password(password)
        return attrs


class EmployerRegistrationSerializer(serializers.Serializer):
    full_name = serializers.CharField(min_length=2, max_length=150)
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, min_length=10, max_length=128)
    password_confirm = serializers.CharField(write_only=True, min_length=10, max_length=128)
    organization_name = serializers.CharField(min_length=2, max_length=180)
    accept_terms = serializers.BooleanField()

    def validate_email(self, value: str) -> str:
        normalized = UserManager.normalize_email(value)
        if User.objects.filter(email=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_accept_terms(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError("You must accept the Terms of Service and Privacy Policy.")
        return value

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        password = str(attrs.get("password", ""))
        password_confirm = str(attrs.get("password_confirm", ""))
        if password != password_confirm:
            raise serializers.ValidationError({"password_confirm": "Passwords do not match."})
        password_validation.validate_password(password)
        return attrs


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, max_length=128)

    def validate_email(self, value: str) -> str:
        return UserManager.normalize_email(value)


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=16, max_length=256)
    new_password = serializers.CharField(write_only=True, min_length=10, max_length=128)
    new_password_confirm = serializers.CharField(write_only=True, min_length=10, max_length=128)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        pw = str(attrs.get("new_password", ""))
        pw_confirm = str(attrs.get("new_password_confirm", ""))
        if pw != pw_confirm:
            raise serializers.ValidationError({"new_password_confirm": "Passwords do not match."})
        password_validation.validate_password(pw)
        return attrs


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, max_length=128)
    new_password = serializers.CharField(write_only=True, min_length=10, max_length=128)
    new_password_confirm = serializers.CharField(write_only=True, min_length=10, max_length=128)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        pw = str(attrs.get("new_password", ""))
        pw_confirm = str(attrs.get("new_password_confirm", ""))
        if pw != pw_confirm:
            raise serializers.ValidationError({"new_password_confirm": "Passwords do not match."})
        password_validation.validate_password(pw, user=self.context.get("user"))
        return attrs


class EmailVerificationSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=16, max_length=256)


class EmailVerificationResendSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
