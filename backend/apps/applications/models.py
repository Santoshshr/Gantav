"""Core models, PostgreSQL constraints, indexes, and append-only audit records for applications."""
from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.applications.constants import (
    APPLICATION_OUTBOX_EVENT_TYPES,
    DEFAULT_CV_CONSENT_VERSION,
    JOB_MODERATION_OUTBOX_EVENT_TYPES,
    ORGANIZATION_OUTBOX_EVENT_TYPES,
    TERMINAL_APPLICATION_STATUSES,
    ApplicationStatus,
    ConsentEventType,
    ConsentPurpose,
    DocumentAccessResult,
    InterviewMode,
    InterviewOutcome,
    InterviewStatus,
    OfferStatus,
    OutboxEventStatus,
    OutboxEventType,
)
from apps.core.models import TimeStampedUUIDModel
from apps.jobs.models import SalaryPeriod


class AppendOnlyModelMixin(models.Model):
    """Application-level append-only safeguard for audit and history records.

    Note: This prevents accidental updates or deletes via Django ORM workflows.
    It does not protect against privileged database administrators or raw SQL.
    """

    class Meta:
        abstract = True

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise PermissionError(f"{self.__class__.__name__} records are append-only and cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object):  # type: ignore[override]
        raise PermissionError(f"{self.__class__.__name__} records are append-only and cannot be deleted.")


class JobApplication(TimeStampedUUIDModel):
    """Central candidate application linked to a JobPosting and JobSeekerProfile.

    Organization ownership is derived authoritatively from `job.organization` to avoid
    cross-tenant drift from redundantly stored organization foreign keys.
    """

    job = models.ForeignKey(
        "jobs.JobPosting",
        on_delete=models.PROTECT,
        related_name="applications",
    )
    candidate_profile = models.ForeignKey(
        "candidates.JobSeekerProfile",
        on_delete=models.PROTECT,
        related_name="applications",
    )
    status = models.CharField(
        max_length=20,
        choices=ApplicationStatus.choices,
        default=ApplicationStatus.SUBMITTED,
        db_index=True,
    )
    cover_letter = models.TextField(max_length=5000, blank=True)
    screening_answers = models.JSONField(default=list, blank=True)
    candidate_snapshot = models.JSONField(default=dict, blank=True)
    idempotency_key = models.UUIDField(null=True, blank=True)

    submitted_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_status_changed_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_status_changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="application_status_changes",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    shortlisted_at = models.DateTimeField(null=True, blank=True)
    hired_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(max_length=1000, blank=True)
    withdrawal_reason = models.TextField(max_length=500, blank=True)

    class Meta:
        db_table = "applications_job_application"
        ordering = ["-submitted_at"]
        constraints = [
            # Enforces one application per candidate per job, including preventing
            # reapplication after withdrawal in the MVP.
            models.UniqueConstraint(
                fields=["job", "candidate_profile"],
                name="unique_application_per_job_candidate",
            ),
            models.UniqueConstraint(
                fields=["candidate_profile", "idempotency_key"],
                condition=Q(idempotency_key__isnull=False),
                name="unique_candidate_app_idempotency_key",
            ),
            models.CheckConstraint(
                condition=~Q(status=ApplicationStatus.WITHDRAWN) | Q(withdrawn_at__isnull=False),
                name="app_withdrawn_requires_timestamp",
            ),
            models.CheckConstraint(
                condition=~Q(status=ApplicationStatus.REJECTED) | Q(rejected_at__isnull=False),
                name="app_rejected_requires_timestamp",
            ),
            models.CheckConstraint(
                condition=~Q(status=ApplicationStatus.HIRED) | Q(hired_at__isnull=False),
                name="app_hired_requires_timestamp",
            ),
        ]
        indexes = [
            models.Index(fields=["candidate_profile", "-submitted_at"], name="app_candidate_submitted_idx"),
            models.Index(fields=["job", "status", "-submitted_at"], name="app_job_status_submitted_idx"),
            models.Index(fields=["job", "-submitted_at"], name="app_job_submitted_idx"),
            models.Index(fields=["status", "-submitted_at"], name="app_status_submitted_idx"),
        ]

    @property
    def organization(self):
        return self.job.organization

    @property
    def organization_id(self):
        return self.job.organization_id

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_APPLICATION_STATUSES

    def __str__(self) -> str:
        return f"JobApplication<{self.id}> ({self.status})"


class ApplicationDocument(TimeStampedUUIDModel):
    """Application-specific link to an authoritative CandidateDocument (no file duplication).

    Stores an immutable metadata snapshot at selection time (filename, size, MIME, SHA-256
    digest, selection timestamp) while referencing the authoritative `CandidateDocument`.
    Note: `CandidateDocument` is mutable in lifecycle status (e.g., deletion), so runtime
    employer download authorization must always verify both active consent AND current
    document integrity (`is_downloadable` and matching `sha256_checksum`).
    """

    application = models.OneToOneField(
        JobApplication,
        on_delete=models.PROTECT,
        related_name="selected_document",
    )
    candidate_profile = models.ForeignKey(
        "candidates.JobSeekerProfile",
        on_delete=models.PROTECT,
        related_name="application_documents",
    )
    document = models.ForeignKey(
        "storage.CandidateDocument",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="application_links",
    )
    source_document_id = models.UUIDField(db_index=True)
    original_filename = models.CharField(max_length=255)
    file_extension = models.CharField(max_length=10)
    mime_type = models.CharField(max_length=120)
    file_size_bytes = models.PositiveIntegerField()
    sha256_checksum = models.CharField(max_length=64)
    selected_at = models.DateTimeField(default=timezone.now)

    # Current consent state projection (authoritative history lives in ApplicationDocumentConsent)
    consent_granted = models.BooleanField(default=False)
    consent_revoked = models.BooleanField(default=False, db_index=True)
    consent_revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "applications_document"
        ordering = ["-selected_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(consent_revoked=False) | Q(consent_granted=True),
                name="app_doc_revoked_requires_granted",
            ),
            models.CheckConstraint(
                condition=Q(consent_revoked=False) | Q(consent_revoked_at__isnull=False),
                name="app_doc_revoked_requires_timestamp",
            ),
        ]
        indexes = [
            models.Index(fields=["candidate_profile", "consent_revoked"], name="app_doc_cand_revoked_idx"),
            models.Index(fields=["document", "consent_revoked"], name="app_doc_file_revoked_idx"),
        ]

    @property
    def has_active_consent(self) -> bool:
        return bool(self.consent_granted and not self.consent_revoked)

    def is_document_integrity_valid(self) -> bool:
        """Verify the underlying CandidateDocument still exists, is clean/active, owned, and unchanged."""
        if self.document is None:
            return False
        return bool(
            self.document.id == self.source_document_id
            and self.document.candidate_profile_id == self.candidate_profile_id
            and self.document.is_downloadable
            and self.document.sha256_checksum == self.sha256_checksum
        )

    def clean(self) -> None:
        super().clean()
        if self.application_id and self.candidate_profile_id:
            if self.application.candidate_profile_id != self.candidate_profile_id:
                raise ValidationError("ApplicationDocument candidate must match JobApplication candidate.")
        if self.document_id and self.candidate_profile_id:
            if self.document.candidate_profile_id != self.candidate_profile_id:
                raise ValidationError("Selected CandidateDocument must belong to the applicant.")

    def __str__(self) -> str:
        return f"ApplicationDocument<{self.id}> (app={self.application_id})"


class ApplicationDocumentConsent(AppendOnlyModelMixin, TimeStampedUUIDModel):
    """Append-only audit ledger of CV-sharing consent grants and revocations.

    Revoking consent inserts a new `REVOKED` event row rather than overwriting the
    original `GRANTED` row, preserving full consent history for privacy audits.
    """

    application = models.ForeignKey(
        JobApplication,
        on_delete=models.PROTECT,
        related_name="consent_events",
    )
    application_document = models.ForeignKey(
        ApplicationDocument,
        on_delete=models.PROTECT,
        related_name="consent_events",
    )
    candidate_profile = models.ForeignKey(
        "candidates.JobSeekerProfile",
        on_delete=models.PROTECT,
        related_name="consent_events",
    )
    document = models.ForeignKey(
        "storage.CandidateDocument",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="consent_events",
    )
    source_document_id = models.UUIDField(db_index=True)
    event_type = models.CharField(
        max_length=16,
        choices=ConsentEventType.choices,
        db_index=True,
    )
    purpose = models.CharField(
        max_length=48,
        choices=ConsentPurpose.choices,
        default=ConsentPurpose.JOB_APPLICATION_CV_REVIEW,
    )
    consent_version = models.CharField(max_length=32, default=DEFAULT_CV_CONSENT_VERSION)
    consent_text_hash = models.CharField(max_length=64, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="application_consent_actions",
    )
    actor_role = models.CharField(max_length=32, blank=True)
    reason = models.CharField(max_length=255, blank=True)
    correlation_id = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "applications_document_consent"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["application", "event_type", "-created_at"], name="app_consent_app_type_idx"),
            models.Index(fields=["candidate_profile", "-created_at"], name="app_consent_cand_idx"),
        ]

    def __str__(self) -> str:
        return f"ApplicationDocumentConsent<{self.event_type}> (app={self.application_id})"


class ApplicationStatusHistory(AppendOnlyModelMixin, TimeStampedUUIDModel):
    """Append-only audit history of every JobApplication status transition."""

    application = models.ForeignKey(
        JobApplication,
        on_delete=models.PROTECT,
        related_name="status_history",
    )
    from_status = models.CharField(
        max_length=20,
        choices=ApplicationStatus.choices,
        blank=True,
    )
    to_status = models.CharField(
        max_length=20,
        choices=ApplicationStatus.choices,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="application_status_history_actions",
    )
    actor_role = models.CharField(max_length=32, blank=True)
    actor_organization_id = models.UUIDField(null=True, blank=True)
    reason = models.TextField(max_length=1000, blank=True)
    is_candidate_visible = models.BooleanField(default=True)
    correlation_id = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "applications_status_history"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["application", "created_at"], name="app_history_app_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.application_id}: {self.from_status or 'NEW'} -> {self.to_status}"


class ApplicationInternalNote(AppendOnlyModelMixin, TimeStampedUUIDModel):
    """Employer-only, append-only internal recruitment note (never visible to candidates).

    Organization context is derived from `application.job.organization` and verified at write time.
    """

    application = models.ForeignKey(
        JobApplication,
        on_delete=models.PROTECT,
        related_name="internal_notes",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="application_internal_notes",
    )
    author_role = models.CharField(max_length=32, blank=True)
    body = models.TextField(max_length=3000)
    correlation_id = models.CharField(max_length=64, blank=True)

    class Meta:
        db_table = "applications_internal_note"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["application", "-created_at"], name="app_note_app_created_idx"),
        ]

    @property
    def organization(self):
        return self.application.job.organization

    @property
    def organization_id(self):
        return self.application.job.organization_id

    def __str__(self) -> str:
        return f"ApplicationInternalNote<{self.id}> (app={self.application_id})"


class ApplicationInterview(TimeStampedUUIDModel):
    """Minimal structured interview record scoped to a JobApplication."""

    application = models.ForeignKey(
        JobApplication,
        on_delete=models.PROTECT,
        related_name="interviews",
    )
    organizer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="organized_interviews",
    )
    stage_name = models.CharField(max_length=120)
    mode = models.CharField(
        max_length=16,
        choices=InterviewMode.choices,
        default=InterviewMode.VIDEO,
    )
    scheduled_start = models.DateTimeField(db_index=True)
    scheduled_end = models.DateTimeField()
    timezone_name = models.CharField(max_length=64, default="Asia/Kathmandu")
    location_or_instructions = models.TextField(max_length=1500, blank=True)
    status = models.CharField(
        max_length=20,
        choices=InterviewStatus.choices,
        default=InterviewStatus.SCHEDULED,
        db_index=True,
    )
    outcome = models.CharField(
        max_length=20,
        choices=InterviewOutcome.choices,
        default=InterviewOutcome.PENDING,
    )
    internal_feedback = models.TextField(max_length=3000, blank=True)

    class Meta:
        db_table = "applications_interview"
        ordering = ["scheduled_start"]
        constraints = [
            models.CheckConstraint(
                condition=Q(scheduled_end__gt=F("scheduled_start")),
                name="interview_end_after_start",
            ),
        ]
        indexes = [
            models.Index(fields=["application", "scheduled_start"], name="app_interview_app_start_idx"),
        ]

    @property
    def organization_id(self):
        return self.application.job.organization_id

    def clean(self) -> None:
        super().clean()
        if self.scheduled_start and self.scheduled_end and self.scheduled_end <= self.scheduled_start:
            raise ValidationError({"scheduled_end": "Interview end time must be after start time."})

    def __str__(self) -> str:
        return f"ApplicationInterview<{self.id}> ({self.stage_name}, {self.status})"


class ApplicationOffer(TimeStampedUUIDModel):
    """Formal employment offer with its own lifecycle distinct from JobApplication.

    Only organization OWNER and ADMIN roles may create, modify, issue, or withdraw offers.
    Candidate declining an offer transitions OfferStatus to DECLINED (never WITHDRAWN on
    the JobApplication).
    """

    application = models.ForeignKey(
        JobApplication,
        on_delete=models.PROTECT,
        related_name="offers",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_offers",
    )
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="issued_offers",
    )
    status = models.CharField(
        max_length=20,
        choices=OfferStatus.choices,
        default=OfferStatus.DRAFT,
        db_index=True,
    )
    salary_currency = models.CharField(max_length=3, default="NPR")
    salary_amount = models.PositiveIntegerField()
    salary_period = models.CharField(
        max_length=20,
        choices=SalaryPeriod.choices,
        default=SalaryPeriod.MONTHLY,
    )
    start_date = models.DateField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    terms_summary = models.TextField(max_length=3000, blank=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    response_note = models.TextField(max_length=1000, blank=True)

    class Meta:
        db_table = "applications_offer"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["application"],
                condition=Q(status=OfferStatus.ISSUED),
                name="unique_active_issued_offer_per_application",
            ),
            models.CheckConstraint(
                condition=Q(salary_amount__gt=0),
                name="offer_salary_amount_positive",
            ),
            models.CheckConstraint(
                condition=~Q(status=OfferStatus.ISSUED) | Q(issued_at__isnull=False),
                name="offer_issued_requires_timestamp",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=[OfferStatus.ACCEPTED, OfferStatus.DECLINED])
                | Q(responded_at__isnull=False),
                name="offer_responded_requires_timestamp",
            ),
            models.CheckConstraint(
                condition=~Q(status=OfferStatus.WITHDRAWN) | Q(withdrawn_at__isnull=False),
                name="offer_withdrawn_requires_timestamp",
            ),
        ]
        indexes = [
            models.Index(fields=["application", "status", "-created_at"], name="app_offer_app_status_idx"),
        ]

    @property
    def organization_id(self):
        return self.application.job.organization_id

    def __str__(self) -> str:
        return f"ApplicationOffer<{self.id}> ({self.status})"


class ApplicationOutboxEvent(TimeStampedUUIDModel):
    """Durable transactional outbox record written atomically with domain events.

    Phase 6.7 Celery workers will poll/drain PENDING events idempotently via Brevo and
    in-app notifications so crashes after DB commit never lose notification events.
    Payloads must never include CV contents, attachments, or signed download URLs.
    """

    application = models.ForeignKey(
        JobApplication,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="outbox_events",
    )
    organization = models.ForeignKey(
        "employers.EmployerOrganization",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="outbox_events",
    )
    job = models.ForeignKey(
        "jobs.JobPosting",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="outbox_events",
    )
    event_type = models.CharField(
        max_length=48,
        choices=OutboxEventType.choices,
        db_index=True,
    )
    dedupe_key = models.CharField(max_length=128, unique=True)
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=16,
        choices=OutboxEventStatus.choices,
        default=OutboxEventStatus.PENDING,
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=255, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    locked_by = models.CharField(max_length=128, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "applications_outbox_event"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        event_type__in=APPLICATION_OUTBOX_EVENT_TYPES,
                        application__isnull=False,
                        organization__isnull=True,
                        job__isnull=True,
                    )
                    | Q(
                        event_type__in=ORGANIZATION_OUTBOX_EVENT_TYPES,
                        organization__isnull=False,
                        application__isnull=True,
                        job__isnull=True,
                    )
                    | Q(
                        event_type__in=JOB_MODERATION_OUTBOX_EVENT_TYPES,
                        job__isnull=False,
                        application__isnull=True,
                        organization__isnull=True,
                    )
                ),
                name="outbox_event_exact_target_by_type",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "created_at"], name="app_outbox_status_created_idx"),
            models.Index(
                fields=["status", "next_attempt_at", "created_at"],
                name="app_outbox_due_idx",
            ),
            models.Index(
                fields=["status", "lease_expires_at"],
                name="app_outbox_lease_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"ApplicationOutboxEvent<{self.event_type}> ({self.status})"


class DocumentAccessLog(AppendOnlyModelMixin, TimeStampedUUIDModel):
    """Append-only security audit log for employer CV download authorization attempts.

    Never stores signed URLs, R2 credentials, raw storage keys, or CV contents.
    Uses PROTECT on application and organization references so audit evidence is not
    accidentally cascade-deleted.
    """

    application = models.ForeignKey(
        JobApplication,
        on_delete=models.PROTECT,
        related_name="document_access_logs",
    )
    application_document = models.ForeignKey(
        ApplicationDocument,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="access_logs",
    )
    source_document_id = models.UUIDField(null=True, blank=True, db_index=True)
    employer_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employer_document_access_logs",
    )
    organization = models.ForeignKey(
        "employers.EmployerOrganization",
        on_delete=models.PROTECT,
        related_name="document_access_logs",
    )
    membership_role = models.CharField(max_length=32, blank=True)
    access_result = models.CharField(
        max_length=16,
        choices=DocumentAccessResult.choices,
        db_index=True,
    )
    denial_reason = models.CharField(max_length=64, blank=True)
    correlation_id = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "applications_document_access_log"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["application", "-created_at"], name="app_doc_access_app_idx"),
            models.Index(fields=["organization", "-created_at"], name="app_doc_access_org_idx"),
            models.Index(fields=["access_result", "-created_at"], name="app_doc_access_result_idx"),
        ]

    def __str__(self) -> str:
        return f"DocumentAccessLog<{self.access_result}> (app={self.application_id})"

