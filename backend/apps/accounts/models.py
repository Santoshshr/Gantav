"""Custom User, role/lifecycle enums, and hashed single-use ActionToken models."""
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from apps.core.models import TimeStampedUUIDModel


class UserRole(models.TextChoices):
    JOB_SEEKER = "JOB_SEEKER", "Job Seeker"
    EMPLOYER = "EMPLOYER", "Employer"
    SUPERADMIN = "SUPERADMIN", "Superadmin"


class AccountStatus(models.TextChoices):
    UNVERIFIED = "UNVERIFIED", "Unverified"
    ACTIVE = "ACTIVE", "Active"
    DEACTIVATED = "DEACTIVATED", "Deactivated"
    SUSPENDED = "SUSPENDED", "Suspended"


class TokenPurpose(models.TextChoices):
    EMAIL_VERIFICATION = "EMAIL_VERIFICATION", "Email Verification"
    PASSWORD_RESET = "PASSWORD_RESET", "Password Reset"


class UserManager(BaseUserManager["User"]):
    """Custom manager using normalized lowercase email as the unique identifier."""

    @classmethod
    def normalize_email(cls, email: str) -> str:
        return (email or "").strip().lower()

    def create_user(
        self,
        email: str,
        password: str | None = None,
        full_name: str = "",
        role: str = UserRole.JOB_SEEKER,
        **extra_fields: object,
    ) -> "User":
        if not email:
            raise ValueError("An email address is required.")
        normalized_email = self.normalize_email(email)
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("account_status", AccountStatus.UNVERIFIED)

        user = self.model(
            email=normalized_email,
            full_name=full_name.strip(),
            role=role,
            **extra_fields,
        )
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(
        self,
        email: str,
        password: str,
        full_name: str = "Superadmin",
        **extra_fields: object,
    ) -> "User":
        extra_fields["role"] = UserRole.SUPERADMIN
        extra_fields["is_staff"] = True
        extra_fields["is_superuser"] = True
        extra_fields["is_active"] = True
        extra_fields["is_email_verified"] = True
        extra_fields["email_verified_at"] = timezone.now()
        extra_fields["account_status"] = AccountStatus.ACTIVE
        if not password:
            raise ValueError("Superusers must have a password.")
        return self.create_user(
            email=email,
            password=password,
            full_name=full_name,
            **extra_fields,
        )


class User(AbstractBaseUser, PermissionsMixin, TimeStampedUUIDModel):
    """Primary GANTAV identity model with UUID PK and email-based login."""

    email = models.EmailField(unique=True, max_length=254)
    full_name = models.CharField(max_length=150)
    role = models.CharField(
        max_length=20,
        choices=UserRole.choices,
        default=UserRole.JOB_SEEKER,
        db_index=True,
    )
    account_status = models.CharField(
        max_length=20,
        choices=AccountStatus.choices,
        default=AccountStatus.UNVERIFIED,
        db_index=True,
    )
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    is_email_verified = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    accepted_terms_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        db_table = "accounts_user"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")),
                name="accounts_user_email_lowercase_chk",
            ),
            models.CheckConstraint(
                condition=~models.Q(email=""),
                name="accounts_user_email_nonempty_chk",
            ),
        ]
        indexes = [
            models.Index(fields=["role", "account_status"]),
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        self.email = UserManager.normalize_email(self.email)
        if self.account_status in (AccountStatus.DEACTIVATED, AccountStatus.SUSPENDED):
            self.is_active = False
        super().save(*args, **kwargs)

    @property
    def is_account_usable(self) -> bool:
        return self.is_active and self.account_status not in (
            AccountStatus.DEACTIVATED,
            AccountStatus.SUSPENDED,
        )

    def __str__(self) -> str:
        return f"{self.email} ({self.role})"


class ActionToken(TimeStampedUUIDModel):
    """Single-use, time-limited token stored strictly as a SHA-256 hash."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="action_tokens",
    )
    purpose = models.CharField(max_length=32, choices=TokenPurpose.choices, db_index=True)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "accounts_action_token"
        indexes = [
            models.Index(fields=["user", "purpose", "used_at"]),
        ]

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_used(self) -> bool:
        return self.used_at is not None

    def __str__(self) -> str:
        return f"{self.purpose} token for {self.user_id}"


class EmailChangeRequestStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    CONFIRMED = "CONFIRMED", "Confirmed"
    CANCELLED = "CANCELLED", "Cancelled"
    EXPIRED = "EXPIRED", "Expired"


class EmailChangeAuditEventType(models.TextChoices):
    REQUESTED = "REQUESTED", "Requested"
    VERIFICATION_ISSUED = "VERIFICATION_ISSUED", "Verification Issued"
    CONFIRMED = "CONFIRMED", "Confirmed"
    REJECTED_SUPPRESSED = "REJECTED_SUPPRESSED", "Rejected (Suppressed)"
    REJECTED_TAKEN = "REJECTED_TAKEN", "Rejected (Already Owned)"
    EXPIRED = "EXPIRED", "Expired"
    CANCELLED = "CANCELLED", "Cancelled"
    SECURITY_NOTIFICATION_SUPPRESSED = (
        "SECURITY_NOTIFICATION_SUPPRESSED",
        "Security Notification Suppressed",
    )
    SECURITY_NOTIFICATION_SENT = (
        "SECURITY_NOTIFICATION_SENT",
        "Security Notification Sent",
    )


class EmailChangeRequest(TimeStampedUUIDModel):
    """Single-use, expiring verification request bound to (user, previous_email, target_email).

    Stores strictly the SHA-256 token hash (never the raw verification token). Enforces at most
    one active PENDING request per user via a PostgreSQL partial unique constraint.
    """

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="email_change_requests",
    )
    previous_email = models.EmailField(max_length=254)
    target_email = models.EmailField(max_length=254, db_index=True)
    token_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=16,
        choices=EmailChangeRequestStatus.choices,
        default=EmailChangeRequestStatus.PENDING,
        db_index=True,
    )
    expires_at = models.DateTimeField(db_index=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "accounts_email_change_request"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status=EmailChangeRequestStatus.PENDING),
                name="accounts_email_chg_one_pending_per_user",
            ),
            models.CheckConstraint(
                condition=models.Q(previous_email=Lower("previous_email"))
                & ~models.Q(previous_email=""),
                name="accounts_email_chg_prev_lower_chk",
            ),
            models.CheckConstraint(
                condition=models.Q(target_email=Lower("target_email"))
                & ~models.Q(target_email=""),
                name="accounts_email_chg_target_lower_chk",
            ),
        ]
        indexes = [
            models.Index(
                fields=["user", "status", "-created_at"],
                name="acc_echg_user_stat_cr_idx",
            ),
            models.Index(
                fields=["status", "expires_at"],
                name="acc_echg_stat_exp_idx",
            ),
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        self.previous_email = UserManager.normalize_email(self.previous_email)
        self.target_email = UserManager.normalize_email(self.target_email)
        super().save(*args, **kwargs)

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    def __str__(self) -> str:
        return f"EmailChangeRequest<{self.id}> ({self.status})"


class EmailChangeAudit(TimeStampedUUIDModel):
    """Append-only (ORM-enforced) audit trail for alternate-email recovery lifecycle events.

    Stores masked email metadata only (never raw verification tokens, passwords, or raw email
    addresses). Note: immutability is enforced at the Django ORM/Admin layer, not via DB triggers.
    """

    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="email_change_audits",
    )
    request = models.ForeignKey(
        EmailChangeRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_events",
    )
    event_type = models.CharField(
        max_length=40,
        choices=EmailChangeAuditEventType.choices,
        db_index=True,
    )
    previous_email_masked = models.CharField(max_length=128, blank=True)
    target_email_masked = models.CharField(max_length=128, blank=True)
    previous_was_suppressed = models.BooleanField(default=False)
    detail = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "accounts_email_change_audit"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["user", "event_type", "-created_at"],
                name="acc_echg_aud_u_ev_cr_idx",
            ),
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise ValidationError("EmailChangeAudit records are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise ValidationError("EmailChangeAudit records cannot be deleted.")

    def __str__(self) -> str:
        return f"EmailChangeAudit<{self.event_type}> (user={self.user_id})"

