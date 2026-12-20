"""Employer organization, membership, verification metadata, and immutable audit models."""
import secrets

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.text import slugify

from apps.core.models import AppendOnlyModelMixin, TimeStampedUUIDModel


class OrganizationVerificationStatus(models.TextChoices):
    PENDING = "PENDING", "Pending Verification"
    VERIFIED = "VERIFIED", "Verified"
    REJECTED = "REJECTED", "Rejected"
    SUSPENDED = "SUSPENDED", "Suspended"


PRE_SUSPENSION_STATUS_CHOICES = [
    (OrganizationVerificationStatus.PENDING, "Pending Verification"),
    (OrganizationVerificationStatus.VERIFIED, "Verified"),
    (OrganizationVerificationStatus.REJECTED, "Rejected"),
]

PRE_SUSPENSION_STATUS_VALUES = (
    OrganizationVerificationStatus.PENDING,
    OrganizationVerificationStatus.VERIFIED,
    OrganizationVerificationStatus.REJECTED,
)


class OrganizationAuditAction(models.TextChoices):
    APPROVE = "APPROVE", "Approve"
    REJECT = "REJECT", "Reject"
    SUSPEND = "SUSPEND", "Suspend"
    REINSTATE = "REINSTATE", "Reinstate"
    RESUBMIT = "RESUBMIT", "Resubmit"


class MembershipRole(models.TextChoices):
    OWNER = "OWNER", "Owner"
    ADMIN = "ADMIN", "Admin"
    RECRUITER = "RECRUITER", "Recruiter"
    VIEWER = "VIEWER", "Viewer"


def generate_unique_org_slug(name: str) -> str:
    base = slugify(name)[:180] or "organization"
    candidate = base
    while EmployerOrganization.objects.filter(slug=candidate).exists():
        suffix = secrets.token_hex(3)
        candidate = f"{base[:190]}-{suffix}"
    return candidate


class EmployerOrganization(TimeStampedUUIDModel):
    """Employer company/organization entity with Superadmin verification lifecycle."""

    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=200, unique=True)
    legal_name = models.CharField(max_length=200, blank=True)
    registration_number = models.CharField(max_length=80, blank=True, default="")
    industry = models.CharField(max_length=120, blank=True)
    description = models.TextField(max_length=3000, blank=True)
    website = models.URLField(max_length=300, blank=True)
    contact_email = models.EmailField(max_length=254, blank=True)
    contact_phone = models.CharField(max_length=32, blank=True)
    headquarters_location = models.CharField(max_length=160, blank=True)
    verification_status = models.CharField(
        max_length=20,
        choices=OrganizationVerificationStatus.choices,
        default=OrganizationVerificationStatus.PENDING,
        db_index=True,
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_organizations",
    )
    rejection_reason = models.TextField(max_length=1000, blank=True, default="")
    suspended_at = models.DateTimeField(null=True, blank=True)
    suspension_reason = models.TextField(max_length=1000, blank=True, default="")
    suspended_from_status = models.CharField(
        max_length=20,
        choices=PRE_SUSPENSION_STATUS_CHOICES,
        blank=True,
        default="",
    )

    class Meta:
        db_table = "employers_organization"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(verification_status=OrganizationVerificationStatus.SUSPENDED)
                | (
                    Q(suspended_at__isnull=False)
                    & ~Q(suspension_reason="")
                    & Q(suspended_from_status__in=PRE_SUSPENSION_STATUS_VALUES)
                ),
                name="org_suspended_requires_metadata",
            ),
            models.CheckConstraint(
                condition=Q(verification_status=OrganizationVerificationStatus.SUSPENDED)
                | (
                    Q(suspended_at__isnull=True)
                    & Q(suspension_reason="")
                    & Q(suspended_from_status="")
                ),
                name="org_active_clears_suspension",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.slug})"


class EmployerOrganizationAuditLog(AppendOnlyModelMixin, TimeStampedUUIDModel):
    """Append-only audit record for organization verification and moderation transitions."""

    organization = models.ForeignKey(
        EmployerOrganization,
        on_delete=models.PROTECT,
        related_name="audit_logs",
    )
    action = models.CharField(
        max_length=24,
        choices=OrganizationAuditAction.choices,
        db_index=True,
    )
    from_status = models.CharField(
        max_length=20,
        choices=OrganizationVerificationStatus.choices,
    )
    to_status = models.CharField(
        max_length=20,
        choices=OrganizationVerificationStatus.choices,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="organization_audit_actions",
    )
    reason = models.TextField(max_length=1000, blank=True, default="")

    class Meta:
        db_table = "employers_organization_audit_log"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["organization", "-created_at"],
                name="emp_org_audit_org_created_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization_id}: {self.action} ({self.from_status} -> {self.to_status})"


class EmployerMembership(TimeStampedUUIDModel):
    """Links an employer user to an EmployerOrganization with a scoped role."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="employer_memberships",
    )
    organization = models.ForeignKey(
        EmployerOrganization,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    role = models.CharField(
        max_length=20,
        choices=MembershipRole.choices,
        default=MembershipRole.OWNER,
    )
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = "employers_membership"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "organization"],
                name="unique_user_employer_organization",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "is_active"]),
            models.Index(fields=["organization", "is_active"]),
        ]

    @property
    def can_manage_profile(self) -> bool:
        return self.is_active and self.role in (MembershipRole.OWNER, MembershipRole.ADMIN)

    def __str__(self) -> str:
        return f"{self.user_id} -> {self.organization_id} ({self.role})"




class EmployerInvitationStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    ACCEPTED = "ACCEPTED", "Accepted"
    REVOKED = "REVOKED", "Revoked"
    EXPIRED = "EXPIRED", "Expired"


class MembershipAuditAction(models.TextChoices):
    INVITE_CREATED = "INVITE_CREATED", "Invite Created"
    INVITE_RESENT = "INVITE_RESENT", "Invite Resent"
    INVITE_REVOKED = "INVITE_REVOKED", "Invite Revoked"
    INVITE_ACCEPTED = "INVITE_ACCEPTED", "Invite Accepted"
    MEMBER_ROLE_CHANGED = "MEMBER_ROLE_CHANGED", "Member Role Changed"
    MEMBER_REMOVED = "MEMBER_REMOVED", "Member Removed"
    MEMBER_LEFT = "MEMBER_LEFT", "Member Left"
    OWNERSHIP_TRANSFERRED = "OWNERSHIP_TRANSFERRED", "Ownership Transferred"


class EmployerInvitation(TimeStampedUUIDModel):
    """Organization-scoped employer team invitation with hashed single-use token."""

    organization = models.ForeignKey(
        EmployerOrganization,
        on_delete=models.CASCADE,
        related_name="invitations",
    )
    invited_email = models.EmailField(max_length=254, db_index=True)
    role = models.CharField(
        max_length=20,
        choices=MembershipRole.choices,
        default=MembershipRole.RECRUITER,
    )
    status = models.CharField(
        max_length=20,
        choices=EmployerInvitationStatus.choices,
        default=EmployerInvitationStatus.PENDING,
        db_index=True,
    )
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="sent_employer_invitations",
    )
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accepted_employer_invitations",
    )
    expires_at = models.DateTimeField(db_index=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    resend_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "employers_invitation"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "invited_email"],
                condition=Q(status=EmployerInvitationStatus.PENDING),
                name="unique_pending_org_invitation_email",
            ),
            models.CheckConstraint(
                condition=~Q(status=EmployerInvitationStatus.ACCEPTED)
                | Q(accepted_at__isnull=False),
                name="inv_accepted_requires_timestamp",
            ),
            models.CheckConstraint(
                condition=~Q(status=EmployerInvitationStatus.REVOKED)
                | Q(revoked_at__isnull=False),
                name="inv_revoked_requires_timestamp",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-created_at"],
                name="emp_inv_org_status_created_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization_id}: {self.invited_email} ({self.role}, {self.status})"


class EmployerMembershipAuditLog(AppendOnlyModelMixin, TimeStampedUUIDModel):
    """Append-only audit trail for employer team invitations and membership changes."""

    organization = models.ForeignKey(
        EmployerOrganization,
        on_delete=models.PROTECT,
        related_name="membership_audit_logs",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="employer_membership_audit_actions",
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employer_membership_audit_targets",
    )
    invitation = models.ForeignKey(
        EmployerInvitation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(
        max_length=32,
        choices=MembershipAuditAction.choices,
        db_index=True,
    )
    target_email = models.EmailField(max_length=254, blank=True, default="")
    from_role = models.CharField(max_length=20, blank=True, default="")
    to_role = models.CharField(max_length=20, blank=True, default="")
    reason = models.TextField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "employers_membership_audit_log"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["organization", "-created_at"],
                name="emp_mem_audit_org_created_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization_id}: {self.action} ({self.target_email})"
