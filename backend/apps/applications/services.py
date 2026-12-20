"""Centralized domain services for applications, consent, notes, interviews, and offers."""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import BinaryIO
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.applications.constants import (
    DEFAULT_CV_CONSENT_VERSION,
    MAX_EMPLOYER_PRESIGNED_URL_TTL_SECONDS,
    RECOMMENDED_EMPLOYER_PRESIGNED_URL_TTL_SECONDS,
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
from apps.applications.models import (
    ApplicationDocument,
    ApplicationDocumentConsent,
    ApplicationInternalNote,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationOutboxEvent,
    ApplicationStatusHistory,
    DocumentAccessLog,
    JobApplication,
)
from apps.applications.permissions import (
    EMPLOYER_READ_ROLES,
    OFFER_MANAGER_ROLES,
    RECRUITMENT_ACTOR_ROLES,
    require_application_candidate_owner,
    require_employer_application_membership,
    require_verified_job_seeker,
    verify_employer_cv_access_authorization,
)
from apps.applications.state_machine import (
    ApplicationDomainError,
    ApplicationEligibilityError,
    ApplicationPermissionError,
    ApplicationTransitionError,
    DocumentAuthorizationError,
    DuplicateApplicationError,
    get_application_transition_rule,
    get_offer_transition_rule,
    validate_transition_reason,
)
from apps.candidates.models import JobSeekerProfile
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    OrganizationVerificationStatus,
)
from apps.jobs.models import JobPosting, JobStatus, SalaryPeriod
from apps.storage.backends import DocumentStorageBackend, get_document_storage
from apps.storage.models import CandidateDocument


def _hash_consent_text(text: str) -> str:
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()


def _build_candidate_snapshot(profile: JobSeekerProfile) -> dict[str, object]:
    return {
        "full_name": profile.full_name,
        "headline": profile.headline,
        "current_location": profile.current_location,
        "experience_level": profile.experience_level,
        "employment_preference": profile.employment_preference,
        "email": profile.user.email,
    }


def _schedule_outbox_drain_safe() -> None:
    """Best-effort post-commit wake-up nudge for Celery outbox workers.

    Never raises: if Redis or Celery is unavailable, the periodic beat sweep still
    recovers PENDING outbox events safely from PostgreSQL.
    """
    try:
        from apps.notifications.tasks import drain_application_outbox_task

        drain_application_outbox_task.delay()
    except Exception as exc:  # pragma: no cover - defensive broker outage guard
        logger.warning("Outbox wake-up nudge skipped (%s); beat sweep will recover.", exc.__class__.__name__)


def _enqueue_outbox_event(
    *,
    application: JobApplication,
    event_type: str,
    dedupe_key: str,
    payload: dict[str, object],
) -> ApplicationOutboxEvent:
    """Persist a durable transactional outbox event inside the active atomic transaction."""
    from apps.notifications.outbox import enqueue_outbox_event

    return enqueue_outbox_event(
        event_type=event_type,
        dedupe_key=dedupe_key,
        application=application,
        payload=payload,
    )


def _validate_job_open_for_application(job: JobPosting) -> None:
    now = timezone.now()
    if job.status != JobStatus.PUBLISHED:
        raise ApplicationEligibilityError("This job is not currently accepting applications.")
    if job.organization.verification_status != OrganizationVerificationStatus.VERIFIED:
        raise ApplicationEligibilityError("This job's organization is not eligible to receive applications.")
    if job.application_deadline is not None and job.application_deadline <= now:
        raise ApplicationEligibilityError("The application deadline for this job has passed.")
    if job.expires_at is not None and job.expires_at <= now:
        raise ApplicationEligibilityError("This job posting has expired.")


@transaction.atomic
def submit_application(
    *,
    candidate_user: User,
    job: JobPosting,
    document: CandidateDocument | None = None,
    cv_consent_accepted: bool = False,
    consent_version: str = DEFAULT_CV_CONSENT_VERSION,
    consent_text: str = "",
    cover_letter: str = "",
    screening_answers: list[dict[str, object]] | None = None,
    idempotency_key: UUID | None = None,
    correlation_id: str = "",
) -> JobApplication:
    """Submit a new candidate application with atomic uniqueness, CV selection, and consent."""
    require_verified_job_seeker(candidate_user)

    profile = (
        JobSeekerProfile.objects.select_for_update()
        .select_related("user")
        .filter(user=candidate_user)
        .first()
    )
    if profile is None:
        raise ApplicationEligibilityError("A job seeker profile is required before applying.")

    # Idempotent replay support
    if idempotency_key is not None:
        existing_idem = JobApplication.objects.filter(
            candidate_profile=profile,
            idempotency_key=idempotency_key,
        ).first()
        if existing_idem is not None:
            if existing_idem.job_id != job.id:
                raise ApplicationEligibilityError("Idempotency key was already used for a different job.")
            return existing_idem

    # Canonical lock order: JobSeekerProfile -> EmployerOrganization -> JobPosting -> CandidateDocument
    locked_org = EmployerOrganization.objects.select_for_update().get(pk=job.organization_id)
    locked_job = (
        JobPosting.objects.select_for_update(of=("self",))
        .select_related("organization")
        .get(pk=job.pk)
    )
    locked_job.organization = locked_org
    _validate_job_open_for_application(locked_job)

    if EmployerMembership.objects.filter(
        user=candidate_user,
        organization_id=locked_job.organization_id,
        is_active=True,
    ).exists():
        raise ApplicationEligibilityError(
            "You cannot apply to a job posted by an organization where you hold an active membership."
        )

    if JobApplication.objects.filter(job=locked_job, candidate_profile=profile).exists():
        raise DuplicateApplicationError("You have already applied to this job.")

    locked_doc: CandidateDocument | None = None
    if document is not None:
        if not cv_consent_accepted:
            raise DocumentAuthorizationError(
                "Explicit CV-sharing consent is required when attaching a CV to an application."
            )
        locked_doc = CandidateDocument.objects.select_for_update().filter(pk=document.pk).first()
        if locked_doc is None or locked_doc.candidate_profile_id != profile.id:
            raise DocumentAuthorizationError("You can only attach your own CV document.")
        if not locked_doc.is_downloadable:
            raise DocumentAuthorizationError(
                "Only active, malware-clean CV documents may be attached to an application."
            )

    now = timezone.now()
    try:
        with transaction.atomic():
            application = JobApplication.objects.create(
                job=locked_job,
                candidate_profile=profile,
                status=ApplicationStatus.SUBMITTED,
                cover_letter=(cover_letter or "").strip()[:5000],
                screening_answers=screening_answers or [],
                candidate_snapshot=_build_candidate_snapshot(profile),
                idempotency_key=idempotency_key,
                submitted_at=now,
                last_status_changed_at=now,
                last_status_changed_by=candidate_user,
            )
    except IntegrityError as exc:
        raise DuplicateApplicationError("You have already applied to this job.") from exc

    if locked_doc is not None:
        app_doc = ApplicationDocument.objects.create(
            application=application,
            candidate_profile=profile,
            document=locked_doc,
            source_document_id=locked_doc.id,
            original_filename=locked_doc.original_filename,
            file_extension=locked_doc.file_extension,
            mime_type=locked_doc.mime_type,
            file_size_bytes=locked_doc.file_size_bytes,
            sha256_checksum=locked_doc.sha256_checksum,
            selected_at=now,
            consent_granted=True,
            consent_revoked=False,
        )
        consent_event = ApplicationDocumentConsent.objects.create(
            application=application,
            application_document=app_doc,
            candidate_profile=profile,
            document=locked_doc,
            source_document_id=locked_doc.id,
            event_type=ConsentEventType.GRANTED,
            purpose=ConsentPurpose.JOB_APPLICATION_CV_REVIEW,
            consent_version=(consent_version or DEFAULT_CV_CONSENT_VERSION)[:32],
            consent_text_hash=_hash_consent_text(consent_text or consent_version),
            actor=candidate_user,
            actor_role=UserRole.JOB_SEEKER,
            correlation_id=correlation_id[:64],
            metadata={"job_id": str(locked_job.id)},
        )
        _enqueue_outbox_event(
            application=application,
            event_type=OutboxEventType.CV_CONSENT_GRANTED,
            dedupe_key=f"consent:{consent_event.id}",
            payload={
                "application_id": str(application.id),
                "job_id": str(locked_job.id),
                "consent_event_id": str(consent_event.id),
            },
        )

    history = ApplicationStatusHistory.objects.create(
        application=application,
        from_status="",
        to_status=ApplicationStatus.SUBMITTED,
        actor=candidate_user,
        actor_role=UserRole.JOB_SEEKER,
        is_candidate_visible=True,
        correlation_id=correlation_id[:64],
    )
    _enqueue_outbox_event(
        application=application,
        event_type=OutboxEventType.APPLICATION_SUBMITTED,
        dedupe_key=f"app_submit:{application.id}:{history.id}",
        payload={
            "application_id": str(application.id),
            "job_id": str(locked_job.id),
            "organization_id": str(locked_job.organization_id),
            "status": ApplicationStatus.SUBMITTED,
        },
    )
    return application


@transaction.atomic
def transition_application_status(
    *,
    application: JobApplication,
    to_status: str,
    actor: User,
    reason: str = "",
    expected_from_status: str | None = None,
    correlation_id: str = "",
) -> JobApplication:
    """Centralized, row-locked state transition for JobApplication with append-only history."""
    locked = (
        JobApplication.objects.select_for_update(of=("self",))
        .select_related("job", "job__organization", "candidate_profile", "candidate_profile__user")
        .get(pk=application.pk)
    )
    if expected_from_status is not None and locked.status != expected_from_status:
        raise ApplicationTransitionError(
            f"Stale application status: expected '{expected_from_status}', found '{locked.status}'."
        )

    rule = get_application_transition_rule(locked.status, to_status)
    cleaned_reason = validate_transition_reason(rule, reason)

    actor_role: str
    actor_org_id: UUID | None = None

    if rule.actor_scope == "CANDIDATE":
        require_application_candidate_owner(actor, locked)
        actor_role = UserRole.JOB_SEEKER
    elif rule.actor_scope == "EMPLOYER_RECRUITMENT":
        if locked.job.status == JobStatus.ARCHIVED:
            raise ApplicationTransitionError("Cannot transition applications on an archived job.")
        membership = require_employer_application_membership(
            user=actor,
            application=locked,
            allowed_roles=RECRUITMENT_ACTOR_ROLES,
        )
        actor_role = membership.role
        actor_org_id = membership.organization_id
    elif rule.actor_scope == "EMPLOYER_OFFER_MANAGER":
        if locked.job.status == JobStatus.ARCHIVED:
            raise ApplicationTransitionError("Cannot transition applications on an archived job.")
        membership = require_employer_application_membership(
            user=actor,
            application=locked,
            allowed_roles=OFFER_MANAGER_ROLES,
        )
        actor_role = membership.role
        actor_org_id = membership.organization_id
    else:
        raise ApplicationTransitionError(f"Unsupported actor scope '{rule.actor_scope}'.")

    prev_status = locked.status
    now = timezone.now()
    locked.status = to_status
    locked.last_status_changed_at = now
    locked.last_status_changed_by = actor

    update_fields = ["status", "last_status_changed_at", "last_status_changed_by", "updated_at"]
    if to_status == ApplicationStatus.UNDER_REVIEW and locked.reviewed_at is None:
        locked.reviewed_at = now
        update_fields.append("reviewed_at")
    elif to_status == ApplicationStatus.SHORTLISTED and locked.shortlisted_at is None:
        locked.shortlisted_at = now
        update_fields.append("shortlisted_at")
    elif to_status == ApplicationStatus.HIRED:
        locked.hired_at = now
        update_fields.append("hired_at")
    elif to_status == ApplicationStatus.REJECTED:
        locked.rejected_at = now
        locked.rejection_reason = cleaned_reason
        update_fields.extend(["rejected_at", "rejection_reason"])
    elif to_status == ApplicationStatus.WITHDRAWN:
        locked.withdrawn_at = now
        locked.withdrawal_reason = cleaned_reason[:500]
        update_fields.extend(["withdrawn_at", "withdrawal_reason"])

    locked.save(update_fields=update_fields)

    history = ApplicationStatusHistory.objects.create(
        application=locked,
        from_status=prev_status,
        to_status=to_status,
        actor=actor,
        actor_role=actor_role,
        actor_organization_id=actor_org_id,
        reason=cleaned_reason,
        is_candidate_visible=True,
        correlation_id=correlation_id[:64],
    )

    outbox_type = (
        OutboxEventType.APPLICATION_WITHDRAWN
        if to_status == ApplicationStatus.WITHDRAWN
        else OutboxEventType.APPLICATION_STATUS_CHANGED
    )
    _enqueue_outbox_event(
        application=locked,
        event_type=outbox_type,
        dedupe_key=f"app_status:{history.id}",
        payload={
            "application_id": str(locked.id),
            "job_id": str(locked.job_id),
            "from_status": prev_status,
            "to_status": to_status,
            "history_id": str(history.id),
        },
    )
    return locked


def withdraw_application(
    *,
    application: JobApplication,
    candidate_user: User,
    reason: str = "",
    correlation_id: str = "",
) -> JobApplication:
    """Candidate-initiated terminal withdrawal (also revokes active CV consent if present).

    Follows canonical lock order (CandidateDocument -> JobApplication -> ApplicationDocument)
    to avoid PostgreSQL FK FOR KEY SHARE deadlocks with concurrent employer CV downloads.
    """
    with transaction.atomic():
        ref_doc_id = (
            ApplicationDocument.objects.filter(application_id=application.pk)
            .values_list("document_id", flat=True)
            .first()
        )
        if ref_doc_id is not None:
            CandidateDocument.objects.select_for_update().filter(pk=ref_doc_id).first()

        updated = transition_application_status(
            application=application,
            to_status=ApplicationStatus.WITHDRAWN,
            actor=candidate_user,
            reason=reason,
            correlation_id=correlation_id,
        )
        app_doc = (
            ApplicationDocument.objects.select_for_update()
            .filter(application_id=updated.id, consent_granted=True, consent_revoked=False)
            .first()
        )
        if app_doc is not None:
            _record_consent_revocation_locked(
                application=updated,
                app_doc=app_doc,
                actor=candidate_user,
                reason="Application withdrawn by candidate.",
                correlation_id=correlation_id,
            )
        return updated


def _record_consent_revocation_locked(
    *,
    application: JobApplication,
    app_doc: ApplicationDocument,
    actor: User | None,
    reason: str,
    correlation_id: str,
    actor_role: str = UserRole.JOB_SEEKER,
) -> ApplicationDocumentConsent:
    now = timezone.now()
    app_doc.consent_revoked = True
    app_doc.consent_revoked_at = now
    app_doc.save(update_fields=["consent_revoked", "consent_revoked_at", "updated_at"])

    revocation = ApplicationDocumentConsent.objects.create(
        application=application,
        application_document=app_doc,
        candidate_profile=application.candidate_profile,
        document=app_doc.document,
        source_document_id=app_doc.source_document_id,
        event_type=ConsentEventType.REVOKED,
        purpose=ConsentPurpose.JOB_APPLICATION_CV_REVIEW,
        consent_version=DEFAULT_CV_CONSENT_VERSION,
        actor=actor,
        actor_role=actor_role,
        reason=(reason or "Revoked by candidate.")[:255],
        correlation_id=correlation_id[:64],
    )
    _enqueue_outbox_event(
        application=application,
        event_type=OutboxEventType.CV_CONSENT_REVOKED,
        dedupe_key=f"consent_revoke:{revocation.id}",
        payload={
            "application_id": str(application.id),
            "consent_event_id": str(revocation.id),
        },
    )
    return revocation


@transaction.atomic
def revoke_cv_consent(
    *,
    application: JobApplication,
    candidate_user: User,
    reason: str = "",
    correlation_id: str = "",
    allow_idempotent: bool = False,
) -> ApplicationDocumentConsent:
    """Revoke employer CV-sharing consent independently without withdrawing the application.

    - Follows canonical lock order: CandidateDocument -> JobApplication -> ApplicationDocument
      to prevent PostgreSQL FK FOR KEY SHARE deadlocks with concurrent employer CV downloads.
    - Preserves JobApplication status and ApplicationStatusHistory.
    - Inserts a new REVOKED row in ApplicationDocumentConsent (never overwrites GRANTED).
    - Does NOT delete the underlying CandidateDocument.
    - When `allow_idempotent=True`, repeated revocation returns the existing REVOKED record
      without creating duplicate consent events.
    """
    ref_doc_id = (
        ApplicationDocument.objects.filter(application_id=application.pk)
        .values_list("document_id", flat=True)
        .first()
    )
    if ref_doc_id is not None:
        CandidateDocument.objects.select_for_update().filter(pk=ref_doc_id).first()

    locked_app = (
        JobApplication.objects.select_for_update(of=("self",))
        .select_related("candidate_profile", "candidate_profile__user")
        .get(pk=application.pk)
    )
    require_application_candidate_owner(candidate_user, locked_app)

    app_doc = (
        ApplicationDocument.objects.select_for_update()
        .filter(application_id=locked_app.id)
        .first()
    )
    if app_doc is None or not app_doc.consent_granted:
        raise DocumentAuthorizationError("No active CV-sharing consent exists for this application.")
    if app_doc.consent_revoked:
        if allow_idempotent:
            existing_revocation = (
                ApplicationDocumentConsent.objects.filter(
                    application_id=locked_app.id,
                    application_document_id=app_doc.id,
                    event_type=ConsentEventType.REVOKED,
                )
                .order_by("-created_at")
                .first()
            )
            if existing_revocation is not None:
                return existing_revocation
        raise DocumentAuthorizationError("CV-sharing consent has already been revoked for this application.")

    return _record_consent_revocation_locked(
        application=locked_app,
        app_doc=app_doc,
        actor=candidate_user,
        reason=reason,
        correlation_id=correlation_id,
    )


def revoke_active_consents_for_document(
    *,
    document: CandidateDocument,
    actor: User | None = None,
    reason: str = "Underlying CV document deleted or replaced by candidate.",
    correlation_id: str = "",
) -> int:
    """Atomically revoke all active application CV consents referencing `document`.

    Intended to be invoked inside `apps.storage.services` atomic deletion/replacement
    transactions so consent revocation and document lifecycle transition commit together.
    - Preserves applications (never withdraws them) and original GRANTED consent records.
    - Never substitutes a replacement CV onto existing applications.
    """
    with transaction.atomic():
        active_links = list(
            ApplicationDocument.objects.select_for_update(of=("self",))
            .select_related("application", "application__candidate_profile", "document")
            .filter(
                document_id=document.id,
                consent_granted=True,
                consent_revoked=False,
            )
            .order_by("id")
        )
        revoked_count = 0
        for app_doc in active_links:
            _record_consent_revocation_locked(
                application=app_doc.application,
                app_doc=app_doc,
                actor=actor,
                reason=reason,
                correlation_id=correlation_id,
                actor_role=UserRole.JOB_SEEKER if actor else "SYSTEM",
            )
            revoked_count += 1
        return revoked_count


@transaction.atomic
def add_internal_note(
    *,
    application: JobApplication,
    author: User,
    body: str,
    correlation_id: str = "",
) -> ApplicationInternalNote:
    """Append an employer-only internal note (strictly org-scoped; never candidate-visible)."""
    locked_app = (
        JobApplication.objects.select_related("job", "job__organization").get(pk=application.pk)
    )
    membership = require_employer_application_membership(
        user=author,
        application=locked_app,
        allowed_roles=RECRUITMENT_ACTOR_ROLES,
    )
    cleaned = (body or "").strip()
    if not cleaned:
        raise ApplicationDomainError("Internal note body cannot be empty.")

    return ApplicationInternalNote.objects.create(
        application=locked_app,
        author=author,
        author_role=membership.role,
        body=cleaned[:3000],
        correlation_id=correlation_id[:64],
    )


def list_internal_notes_for_employer(*, application: JobApplication, user: User):
    """Return internal notes strictly for authorized employer organization members."""
    locked_app = (
        JobApplication.objects.select_related("job", "job__organization").get(pk=application.pk)
    )
    require_employer_application_membership(
        user=user,
        application=locked_app,
        allowed_roles=EMPLOYER_READ_ROLES,
        allow_rejected_org=True,
    )
    return ApplicationInternalNote.objects.select_related("author").filter(application_id=locked_app.id)


@transaction.atomic
def schedule_interview(
    *,
    application: JobApplication,
    organizer: User,
    stage_name: str,
    scheduled_start: datetime,
    scheduled_end: datetime,
    mode: str = InterviewMode.VIDEO,
    timezone_name: str = "Asia/Kathmandu",
    location_or_instructions: str = "",
    advance_to_interview_status: bool = False,
    correlation_id: str = "",
) -> ApplicationInterview:
    """Schedule a structured interview for an authorized organization's application."""
    locked_app = (
        JobApplication.objects.select_for_update(of=("self",))
        .select_related("job", "job__organization", "candidate_profile", "candidate_profile__user")
        .get(pk=application.pk)
    )
    require_employer_application_membership(
        user=organizer,
        application=locked_app,
        allowed_roles=RECRUITMENT_ACTOR_ROLES,
    )
    if locked_app.status in TERMINAL_APPLICATION_STATUSES:
        raise ApplicationTransitionError(
            f"Cannot schedule an interview for an application in terminal status '{locked_app.status}'."
        )
    cleaned_stage = (stage_name or "").strip()
    if not cleaned_stage:
        raise ApplicationDomainError("Interview stage name is required.")
    if scheduled_end <= scheduled_start:
        raise ApplicationDomainError("Interview end time must be after start time.")

    if advance_to_interview_status and locked_app.status != ApplicationStatus.INTERVIEW:
        transition_application_status(
            application=locked_app,
            to_status=ApplicationStatus.INTERVIEW,
            actor=organizer,
            reason=f"Interview scheduled: {cleaned_stage}",
            correlation_id=correlation_id,
        )

    interview = ApplicationInterview.objects.create(
        application=locked_app,
        organizer=organizer,
        stage_name=cleaned_stage[:120],
        mode=mode,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        timezone_name=(timezone_name or "Asia/Kathmandu")[:64],
        location_or_instructions=(location_or_instructions or "").strip()[:1500],
        status=InterviewStatus.SCHEDULED,
        outcome=InterviewOutcome.PENDING,
    )
    _enqueue_outbox_event(
        application=locked_app,
        event_type=OutboxEventType.INTERVIEW_SCHEDULED,
        dedupe_key=f"interview_sched:{interview.id}",
        payload={
            "application_id": str(locked_app.id),
            "interview_id": str(interview.id),
            "stage_name": interview.stage_name,
        },
    )
    return interview


@transaction.atomic
def create_offer_draft(
    *,
    application: JobApplication,
    actor: User,
    salary_amount: int,
    salary_currency: str = "NPR",
    salary_period: str = SalaryPeriod.MONTHLY,
    start_date: date | None = None,
    expires_at: datetime | None = None,
    terms_summary: str = "",
) -> ApplicationOffer:
    """Create a formal offer DRAFT (restricted strictly to organization OWNER and ADMIN)."""
    locked_app = (
        JobApplication.objects.select_for_update(of=("self",))
        .select_related("job", "job__organization")
        .get(pk=application.pk)
    )
    require_employer_application_membership(
        user=actor,
        application=locked_app,
        allowed_roles=OFFER_MANAGER_ROLES,
    )
    if locked_app.job.status == JobStatus.ARCHIVED:
        raise ApplicationTransitionError("Cannot create an offer for an archived job.")
    if locked_app.status in TERMINAL_APPLICATION_STATUSES:
        raise ApplicationTransitionError(
            f"Cannot create an offer for an application in terminal status '{locked_app.status}'."
        )
    if salary_amount <= 0:
        raise ApplicationDomainError("Offer salary amount must be a positive integer.")

    return ApplicationOffer.objects.create(
        application=locked_app,
        created_by=actor,
        status=OfferStatus.DRAFT,
        salary_currency=(salary_currency or "NPR")[:3].upper(),
        salary_amount=salary_amount,
        salary_period=salary_period,
        start_date=start_date,
        expires_at=expires_at,
        terms_summary=(terms_summary or "").strip()[:3000],
    )


@transaction.atomic
def issue_offer(
    *,
    offer: ApplicationOffer,
    actor: User,
    correlation_id: str = "",
) -> ApplicationOffer:
    """Issue a DRAFT offer (OWNER/ADMIN only) and advance JobApplication to OFFERED if needed."""
    locked_offer = (
        ApplicationOffer.objects.select_for_update(of=("self",))
        .select_related("application", "application__job", "application__job__organization")
        .get(pk=offer.pk)
    )
    locked_app = (
        JobApplication.objects.select_for_update(of=("self",))
        .select_related("job", "job__organization", "candidate_profile", "candidate_profile__user")
        .get(pk=locked_offer.application_id)
    )
    require_employer_application_membership(
        user=actor,
        application=locked_app,
        allowed_roles=OFFER_MANAGER_ROLES,
    )
    if locked_app.job.status == JobStatus.ARCHIVED:
        raise ApplicationTransitionError("Cannot issue an offer for an archived job.")
    get_offer_transition_rule(locked_offer.status, OfferStatus.ISSUED)

    if locked_app.status != ApplicationStatus.OFFERED:
        transition_application_status(
            application=locked_app,
            to_status=ApplicationStatus.OFFERED,
            actor=actor,
            reason="Formal employment offer issued.",
            correlation_id=correlation_id,
        )

    now = timezone.now()
    locked_offer.status = OfferStatus.ISSUED
    locked_offer.issued_by = actor
    locked_offer.issued_at = now
    try:
        with transaction.atomic():
            locked_offer.save(update_fields=["status", "issued_by", "issued_at", "updated_at"])
    except IntegrityError as exc:
        raise ApplicationTransitionError(
            "An active ISSUED offer already exists for this application."
        ) from exc

    _enqueue_outbox_event(
        application=locked_app,
        event_type=OutboxEventType.OFFER_ISSUED,
        dedupe_key=f"offer_issued:{locked_offer.id}",
        payload={
            "application_id": str(locked_app.id),
            "offer_id": str(locked_offer.id),
        },
    )
    return locked_offer


@transaction.atomic
def withdraw_offer(
    *,
    offer: ApplicationOffer,
    actor: User,
    reason: str = "",
    correlation_id: str = "",
) -> ApplicationOffer:
    """Withdraw a DRAFT or ISSUED offer (OWNER/ADMIN only)."""
    locked_offer = (
        ApplicationOffer.objects.select_for_update(of=("self",))
        .select_related("application", "application__job", "application__job__organization")
        .get(pk=offer.pk)
    )
    require_employer_application_membership(
        user=actor,
        application=locked_offer.application,
        allowed_roles=OFFER_MANAGER_ROLES,
    )
    if locked_offer.application.job.status == JobStatus.ARCHIVED:
        raise ApplicationTransitionError("Cannot withdraw an offer for an archived job.")
    rule = get_offer_transition_rule(locked_offer.status, OfferStatus.WITHDRAWN)
    cleaned_reason = validate_transition_reason(rule, reason)

    was_issued = locked_offer.status == OfferStatus.ISSUED or locked_offer.issued_at is not None

    locked_offer.status = OfferStatus.WITHDRAWN
    locked_offer.withdrawn_at = timezone.now()
    locked_offer.response_note = cleaned_reason
    locked_offer.save(update_fields=["status", "withdrawn_at", "response_note", "updated_at"])

    # Never emit candidate-facing OFFER_WITHDRAWN when withdrawing an unissued DRAFT offer.
    if was_issued:
        _enqueue_outbox_event(
            application=locked_offer.application,
            event_type=OutboxEventType.OFFER_WITHDRAWN,
            dedupe_key=f"offer_withdrawn:{locked_offer.id}",
            payload={
                "application_id": str(locked_offer.application_id),
                "offer_id": str(locked_offer.id),
            },
        )
    return locked_offer


@transaction.atomic
def respond_to_offer(
    *,
    offer: ApplicationOffer,
    candidate_user: User,
    accept: bool,
    response_note: str = "",
    correlation_id: str = "",
) -> ApplicationOffer:
    """Candidate accepts or declines an ISSUED offer distinctly from application withdrawal.

    - Accepting transitions OfferStatus -> ACCEPTED and JobApplication -> HIRED (recorded
      with candidate acceptance context).
    - Declining transitions OfferStatus -> DECLINED while keeping JobApplication in OFFERED
      (NEVER falsely marking JobApplication as WITHDRAWN or auto-reverting to SHORTLISTED).
    """
    locked_offer = (
        ApplicationOffer.objects.select_for_update(of=("self",))
        .select_related("application", "application__candidate_profile", "application__candidate_profile__user")
        .get(pk=offer.pk)
    )
    locked_app = (
        JobApplication.objects.select_for_update(of=("self",))
        .select_related("job", "job__organization", "candidate_profile", "candidate_profile__user")
        .get(pk=locked_offer.application_id)
    )
    require_application_candidate_owner(candidate_user, locked_app)

    target_status = OfferStatus.ACCEPTED if accept else OfferStatus.DECLINED
    get_offer_transition_rule(locked_offer.status, target_status)

    if locked_offer.expires_at is not None and locked_offer.expires_at <= timezone.now():
        raise ApplicationTransitionError("This offer has expired and can no longer be responded to.")

    now = timezone.now()
    locked_offer.status = target_status
    locked_offer.responded_at = now
    locked_offer.response_note = (response_note or "").strip()[:1000]
    locked_offer.save(update_fields=["status", "responded_at", "response_note", "updated_at"])

    if accept:
        # Offer acceptance transitions application to HIRED via formal offer confirmation
        prev_status = locked_app.status
        if prev_status != ApplicationStatus.OFFERED:
            raise ApplicationTransitionError(
                f"Cannot accept offer while application is in '{prev_status}' status."
            )
        locked_app.status = ApplicationStatus.HIRED
        locked_app.hired_at = now
        locked_app.last_status_changed_at = now
        locked_app.last_status_changed_by = candidate_user
        locked_app.save(
            update_fields=[
                "status",
                "hired_at",
                "last_status_changed_at",
                "last_status_changed_by",
                "updated_at",
            ]
        )
        ApplicationStatusHistory.objects.create(
            application=locked_app,
            from_status=prev_status,
            to_status=ApplicationStatus.HIRED,
            actor=candidate_user,
            actor_role=UserRole.JOB_SEEKER,
            reason="Candidate accepted formal employment offer.",
            is_candidate_visible=True,
            correlation_id=correlation_id[:64],
            metadata={"offer_id": str(locked_offer.id)},
        )

    _enqueue_outbox_event(
        application=locked_app,
        event_type=OutboxEventType.OFFER_ACCEPTED if accept else OutboxEventType.OFFER_DECLINED,
        dedupe_key=f"offer_response:{locked_offer.id}:{target_status}",
        payload={
            "application_id": str(locked_app.id),
            "offer_id": str(locked_offer.id),
            "offer_status": target_status,
        },
    )
    return locked_offer


@transaction.atomic
def anonymize_candidate_application_snapshots(*, candidate_profile: JobSeekerProfile) -> int:
    """Anonymize PII inside candidate_snapshot without deleting audit/status/consent history."""
    placeholder = {
        "full_name": "Anonymized Candidate",
        "headline": "",
        "current_location": "",
        "experience_level": "",
        "employment_preference": "",
        "email": "",
        "anonymized_at": timezone.now().isoformat(),
        "anonymization_ref": uuid.uuid4().hex[:12],
    }
    return JobApplication.objects.filter(candidate_profile=candidate_profile).update(
        candidate_snapshot=placeholder,
        cover_letter="",
        screening_answers=[],
        updated_at=timezone.now(),
    )


ALLOWED_INTERVIEW_TRANSITIONS: dict[str, frozenset[str]] = {
    InterviewStatus.SCHEDULED: frozenset(
        {InterviewStatus.COMPLETED, InterviewStatus.CANCELLED, InterviewStatus.RESCHEDULED, InterviewStatus.NO_SHOW}
    ),
    InterviewStatus.RESCHEDULED: frozenset(
        {InterviewStatus.SCHEDULED, InterviewStatus.COMPLETED, InterviewStatus.CANCELLED, InterviewStatus.NO_SHOW}
    ),
    InterviewStatus.COMPLETED: frozenset(),
    InterviewStatus.CANCELLED: frozenset(),
    InterviewStatus.NO_SHOW: frozenset({InterviewStatus.RESCHEDULED}),
}


def validate_timezone_name(tz_name: str) -> str:
    cleaned = (tz_name or "Asia/Kathmandu").strip()
    try:
        ZoneInfo(cleaned)
    except ZoneInfoNotFoundError as exc:
        raise ApplicationDomainError(f"Invalid timezone '{cleaned}'.") from exc
    return cleaned[:64]


@transaction.atomic
def update_interview(
    *,
    interview: ApplicationInterview,
    actor: User,
    data: dict[str, object],
    correlation_id: str = "",
) -> ApplicationInterview:
    """Update a scheduled interview for an authorized organization's application."""
    locked = (
        ApplicationInterview.objects.select_for_update(of=("self",))
        .select_related("application", "application__job", "application__job__organization")
        .get(pk=interview.pk)
    )
    require_employer_application_membership(
        user=actor,
        application=locked.application,
        allowed_roles=RECRUITMENT_ACTOR_ROLES,
    )

    if "status" in data and data["status"] != locked.status:
        target_status = str(data["status"])
        allowed = ALLOWED_INTERVIEW_TRANSITIONS.get(locked.status, frozenset())
        if target_status not in allowed:
            raise ApplicationTransitionError(
                f"Interview cannot transition from '{locked.status}' to '{target_status}'."
            )

    new_start = data.get("scheduled_start", locked.scheduled_start)
    new_end = data.get("scheduled_end", locked.scheduled_end)
    if new_start and new_end and new_end <= new_start:  # type: ignore[operator]
        raise ApplicationDomainError("Interview end time must be after start time.")

    if "timezone_name" in data:
        data = {**data, "timezone_name": validate_timezone_name(str(data["timezone_name"]))}

    editable_fields = (
        "stage_name",
        "mode",
        "scheduled_start",
        "scheduled_end",
        "timezone_name",
        "location_or_instructions",
        "status",
        "outcome",
        "internal_feedback",
    )
    candidate_visible_fields = frozenset(
        {
            "stage_name",
            "mode",
            "scheduled_start",
            "scheduled_end",
            "timezone_name",
            "location_or_instructions",
        }
    )
    candidate_visible_changed = False
    updated_fields = ["updated_at"]
    for field in editable_fields:
        if field in data:
            old_val = getattr(locked, field)
            new_val = data[field]
            if old_val != new_val:
                if field in candidate_visible_fields:
                    candidate_visible_changed = True
                elif field == "status" and new_val in {
                    InterviewStatus.RESCHEDULED,
                    InterviewStatus.CANCELLED,
                }:
                    candidate_visible_changed = True
            setattr(locked, field, new_val)
            updated_fields.append(field)

    locked.save(update_fields=updated_fields)
    # Never emit candidate-facing INTERVIEW_UPDATED for internal-only outcome/feedback edits.
    if candidate_visible_changed:
        action = "CANCELLED" if locked.status == InterviewStatus.CANCELLED else "RESCHEDULED"
        _enqueue_outbox_event(
            application=locked.application,
            event_type=OutboxEventType.INTERVIEW_UPDATED,
            dedupe_key=f"interview_upd:{locked.id}:{locked.updated_at.isoformat()}",
            payload={
                "application_id": str(locked.application_id),
                "interview_id": str(locked.id),
                "status": locked.status,
                "action": action,
            },
        )
    return locked


@transaction.atomic
def cancel_interview(
    *,
    interview: ApplicationInterview,
    actor: User,
    reason: str = "",
    correlation_id: str = "",
) -> ApplicationInterview:
    """Cancel an active interview (OWNER/ADMIN/RECRUITER only)."""
    locked = (
        ApplicationInterview.objects.select_for_update(of=("self",))
        .select_related("application", "application__job", "application__job__organization")
        .get(pk=interview.pk)
    )
    require_employer_application_membership(
        user=actor,
        application=locked.application,
        allowed_roles=RECRUITMENT_ACTOR_ROLES,
    )
    allowed = ALLOWED_INTERVIEW_TRANSITIONS.get(locked.status, frozenset())
    if InterviewStatus.CANCELLED not in allowed:
        raise ApplicationTransitionError(
            f"Interview in status '{locked.status}' cannot be cancelled."
        )

    locked.status = InterviewStatus.CANCELLED
    if reason:
        note_line = f"[Cancelled] {reason.strip()[:500]}"
        locked.internal_feedback = (
            f"{locked.internal_feedback}\n{note_line}".strip()[:3000]
            if locked.internal_feedback
            else note_line
        )
    locked.save(update_fields=["status", "internal_feedback", "updated_at"])
    _enqueue_outbox_event(
        application=locked.application,
        event_type=OutboxEventType.INTERVIEW_UPDATED,
        dedupe_key=f"interview_cancel:{locked.id}",
        payload={
            "application_id": str(locked.application_id),
            "interview_id": str(locked.id),
            "status": InterviewStatus.CANCELLED,
            "action": "CANCELLED",
        },
    )
    return locked


def _sanitize_download_filename(raw_filename: str, extension: str) -> str:
    """Sanitize display filename to prevent header/path injection in Content-Disposition."""
    base = (raw_filename or "cv").replace("\\", "/").split("/")[-1]
    base = re.sub(r"[\r\n\"']", "", base)
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" ._")
    if not base:
        base = "candidate-cv"
    ext = (extension or "pdf").strip().lower().lstrip(".")
    if not base.lower().endswith(f".{ext}"):
        base = f"{base[:100]}.{ext}"
    return base[:120]


def _classify_denial_reason(exc: Exception) -> str:
    msg = str(exc).lower()
    if "role" in msg:
        return "ROLE_DENIED"
    if "rejected organization" in msg:
        return "ORGANIZATION_REJECTED"
    if "withdrawn" in msg:
        return "APPLICATION_WITHDRAWN"
    if "rejected applications" in msg:
        return "APPLICATION_REJECTED"
    if "jobs in" in msg or "archived" in msg:
        return "JOB_STATUS_INELIGIBLE"
    if "consent" in msg:
        return "CONSENT_INACTIVE_OR_REVOKED"
    if "no cv document" in msg:
        return "NO_DOCUMENT_ATTACHED"
    if "ownership" in msg:
        return "DOCUMENT_OWNERSHIP_MISMATCH"
    if "active, clean, or intact" in msg:
        return "DOCUMENT_INELIGIBLE_OR_TAMPERED"
    return "AUTHORIZATION_DENIED"


@dataclass(frozen=True)
class EmployerCVDownloadArtifact:
    access_log: DocumentAccessLog
    filename: str
    mime_type: str
    signed_url: str | None = None
    expires_in: int | None = None
    stream: BinaryIO | None = None


def prepare_employer_cv_download(
    *,
    user: User,
    application: JobApplication,
    storage: DocumentStorageBackend | None = None,
    ttl_seconds: int = RECOMMENDED_EMPLOYER_PRESIGNED_URL_TTL_SECONDS,
    correlation_id: str = "",
) -> EmployerCVDownloadArtifact:
    """Execute 7-gate CV authorization under row locks, sign short-lived URL, and audit access.

    - Enforces `1 <= ttl_seconds <= 120` (default 90s).
    - Never persists or logs the signed URL.
    - Only records GRANTED in DocumentAccessLog AFTER storage URL generation / stream open succeeds.
    - Records DENIED in DocumentAccessLog for in-organization authorization failures.
    - Residual exposure note: already-issued external R2 URLs remain valid until TTL expiry.
    """
    if ttl_seconds <= 0 or ttl_seconds > MAX_EMPLOYER_PRESIGNED_URL_TTL_SECONDS:
        raise ApplicationDomainError(
            f"Signed URL TTL must be between 1 and {MAX_EMPLOYER_PRESIGNED_URL_TTL_SECONDS} seconds."
        )

    denial_info: dict[str, object] | None = None

    try:
        with transaction.atomic():
            # Canonical lock order (matches storage deletion/replacement & job/org transitions):
            # EmployerOrganization -> JobPosting -> EmployerMembership ->
            # CandidateDocument -> JobApplication -> ApplicationDocument
            ref = (
                JobApplication.objects.select_related("job", "selected_document")
                .only("id", "job_id", "job__organization_id", "selected_document__document_id")
                .get(pk=application.pk)
            )
            locked_org = EmployerOrganization.objects.select_for_update().get(pk=ref.job.organization_id)
            locked_job = JobPosting.objects.select_for_update().get(pk=ref.job_id)
            in_org_membership = (
                EmployerMembership.objects.select_for_update()
                .filter(
                    user=user,
                    organization_id=locked_org.id,
                    is_active=True,
                )
                .first()
            )
            ref_doc_id = None
            try:
                ref_doc_id = ref.selected_document.document_id
            except ApplicationDocument.DoesNotExist:
                ref_doc_id = None
            locked_doc = (
                CandidateDocument.objects.select_for_update().filter(pk=ref_doc_id).first()
                if ref_doc_id is not None
                else None
            )
            locked_app = (
                JobApplication.objects.select_for_update(of=("self",))
                .select_related("candidate_profile")
                .get(pk=application.pk)
            )
            locked_app_doc = (
                ApplicationDocument.objects.select_for_update(of=("self",))
                .filter(application_id=locked_app.id)
                .first()
            )

            try:
                auth_ctx = verify_employer_cv_access_authorization(
                    user=user,
                    application=locked_app,
                    lock_for_update=True,
                    locked_organization=locked_org,
                    locked_job=locked_job,
                    locked_membership=in_org_membership,
                    locked_document=locked_doc,
                    locked_app_doc=locked_app_doc,
                )
            except (ApplicationPermissionError, DocumentAuthorizationError) as exc:
                if in_org_membership is not None:
                    denial_info = {
                        "application": locked_app,
                        "application_document": locked_app_doc,
                        "source_document_id": locked_app_doc.source_document_id if locked_app_doc else None,
                        "employer_user": user,
                        "organization": locked_org,
                        "membership_role": in_org_membership.role,
                        "denial_reason": _classify_denial_reason(exc),
                        "correlation_id": correlation_id[:64],
                    }
                raise

            doc = auth_ctx.document
            safe_filename = _sanitize_download_filename(
                auth_ctx.application_document.original_filename,
                auth_ctx.application_document.file_extension,
            )
            backend = storage or get_document_storage(doc.storage_backend)
            signed_url = backend.generate_download_url(
                key=doc.storage_key,
                filename=safe_filename,
                content_type=doc.mime_type,
                expires_in=ttl_seconds,
            )
            stream: BinaryIO | None = None
            if signed_url is None:
                stream = backend.open_object(key=doc.storage_key)

            # Only record GRANTED after signing/opening succeeded (never on signing failure)
            access_log = DocumentAccessLog.objects.create(
                application=locked_app,
                application_document=auth_ctx.application_document,
                source_document_id=auth_ctx.application_document.source_document_id,
                employer_user=user,
                organization=locked_org,
                membership_role=auth_ctx.membership.role,
                access_result=DocumentAccessResult.GRANTED,
                correlation_id=correlation_id[:64],
                metadata={
                    "backend": backend.backend_name,
                    "ttl_seconds": ttl_seconds if signed_url is not None else 0,
                },
            )
            return EmployerCVDownloadArtifact(
                access_log=access_log,
                filename=safe_filename,
                mime_type=doc.mime_type,
                signed_url=signed_url,
                expires_in=ttl_seconds if signed_url is not None else None,
                stream=stream,
            )
    except (ApplicationPermissionError, DocumentAuthorizationError):
        if denial_info is not None:
            DocumentAccessLog.objects.create(
                access_result=DocumentAccessResult.DENIED,
                metadata={"policy": "seven_gate_employer_cv_authorization"},
                **denial_info,  # type: ignore[arg-type]
            )
        raise

