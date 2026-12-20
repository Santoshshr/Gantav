"""Concurrent-safe transactional outbox consumer, recipient resolver, and retry engine."""
from __future__ import annotations

import logging
import random
import socket
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils import timezone

from apps.accounts.models import AccountStatus, User
from apps.applications.constants import (
    JOB_MODERATION_OUTBOX_EVENT_TYPES,
    ORGANIZATION_OUTBOX_EVENT_TYPES,
    ApplicationStatus,
    InterviewStatus,
    OutboxEventStatus,
    OutboxEventType,
)
from apps.applications.models import (
    ApplicationInterview,
    ApplicationOffer,
    ApplicationOutboxEvent,
    JobApplication,
)
from apps.employers.models import (
    EmployerMembership,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.notifications.models import (
    NotificationChannel,
    NotificationDelivery,
    NotificationDeliveryStatus,
    NotificationPreference,
    ProviderDeliveryStatus,
)
from apps.notifications.services import (
    EmailConfigurationError,
    EmailDeliveryError,
    EmailSuppressedError,
    PermanentEmailError,
    RetryableEmailError,
    send_transactional_email,
)
from apps.notifications.suppression import get_active_suppression

logger = logging.getLogger(__name__)

# Bounded exponential backoff schedule (30s -> 2m -> 10m -> 30m -> 2h)
BACKOFF_SCHEDULE_SECONDS = (30, 120, 600, 1800, 7200)

EMPLOYER_ALERT_ROLES = (
    MembershipRole.OWNER,
    MembershipRole.ADMIN,
    MembershipRole.RECRUITER,
)
EMPLOYER_OFFER_ROLES = (
    MembershipRole.OWNER,
    MembershipRole.ADMIN,
)

# Meaningful candidate-visible status transitions for APPLICATION_STATUS_CHANGED.
# Suppresses low-value UNDER_REVIEW noise and suppresses INTERVIEW (covered by INTERVIEW_SCHEDULED).
CANDIDATE_NOTIFY_STATUSES = frozenset(
    {
        ApplicationStatus.SHORTLISTED,
        ApplicationStatus.OFFERED,
        ApplicationStatus.HIRED,
        ApplicationStatus.REJECTED,
    }
)


@dataclass(frozen=True)
class PlannedNotification:
    """Authoritatively resolved notification plan for one recipient."""

    recipient_user: User
    template_key: str
    subject: str
    summary_line: str
    detail_rows: tuple[tuple[str, str], ...]
    action_label: str
    action_url: str
    footer_note: str = ""
    preference_field: str = ""  # Empty means mandatory (cannot be disabled by user preferences)


def compute_next_attempt_at(
    *,
    attempt_number: int,
    now: datetime,
    retry_after_seconds: int | None = None,
) -> datetime:
    """Compute bounded exponential backoff with ±15% jitter, honoring Retry-After."""
    idx = max(0, min(attempt_number - 1, len(BACKOFF_SCHEDULE_SECONDS) - 1))
    base_seconds = BACKOFF_SCHEDULE_SECONDS[idx]
    jitter_factor = random.uniform(0.85, 1.15)
    delay_seconds = int(round(base_seconds * jitter_factor))
    if retry_after_seconds is not None:
        delay_seconds = max(delay_seconds, min(retry_after_seconds, BACKOFF_SCHEDULE_SECONDS[-1]))
    return now + timedelta(seconds=max(5, delay_seconds))


def _canonical_frontend_url(path: str) -> str:
    base = getattr(settings, "FRONTEND_URL", "http://localhost:3000").rstrip("/")
    clean_path = path if path.startswith("/") else f"/{path}"
    return f"{base}{clean_path}"


def _format_interview_window(interview: ApplicationInterview) -> str:
    tz_name = (interview.timezone_name or "Asia/Kathmandu").strip()
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
        tz_name = "UTC"
    start_local = interview.scheduled_start.astimezone(tz)
    end_local = interview.scheduled_end.astimezone(tz)
    return f"{start_local.strftime('%b %d, %Y %I:%M %p')} – {end_local.strftime('%I:%M %p')} ({tz_name})"


def _is_eligible_user(user: User | None) -> bool:
    return bool(
        user
        and user.is_active
        and getattr(user, "is_account_usable", False)
        and user.is_email_verified
        and user.email
    )


def _get_authorized_employer_users(
    *,
    organization_id: UUID,
    allowed_roles: tuple[str, ...],
    exclude_inactive_orgs: bool = True,
) -> list[User]:
    """Resolve active, verified, usable employer users strictly from authoritative DB memberships.

    When `exclude_inactive_orgs=True` (default for ordinary recruitment alerts), excludes
    REJECTED and SUSPENDED organizations so inactive/suspended employers receive no delayed alerts.
    Moderation notices explicitly pass `exclude_inactive_orgs=False`.
    """
    qs = (
        EmployerMembership.objects.select_related("user", "organization")
        .filter(
            organization_id=organization_id,
            is_active=True,
            role__in=allowed_roles,
            user__is_active=True,
            user__is_email_verified=True,
        )
        .exclude(
            user__account_status__in=(
                AccountStatus.DEACTIVATED,
                AccountStatus.SUSPENDED,
            )
        )
    )
    if exclude_inactive_orgs:
        qs = qs.exclude(
            organization__verification_status__in=(
                OrganizationVerificationStatus.REJECTED,
                OrganizationVerificationStatus.SUSPENDED,
            )
        )
    memberships = qs.order_by("id")
    seen_ids: set[UUID] = set()
    users: list[User] = []
    for membership in memberships:
        user = membership.user
        if user.email and user.id not in seen_ids:
            seen_ids.add(user.id)
            users.append(user)
    return users


def _user_preference_allows(user: User, preference_field: str) -> bool:
    """Evaluate optional user preference lazily at dispatch time (default True if unset).

    Mandatory notifications pass `preference_field=""` and can never be disabled here.
    """
    if not preference_field:
        return True
    pref = (
        NotificationPreference.objects.filter(user_id=user.id)
        .only("email_new_applications", "email_application_updates")
        .first()
    )
    if pref is None:
        return True
    return bool(getattr(pref, preference_field, True))


def _schedule_outbox_drain_safe() -> None:
    """Best-effort post-commit wake-up nudge for Celery outbox workers."""
    try:
        from apps.notifications.tasks import drain_application_outbox_task

        drain_application_outbox_task.delay()
    except Exception as exc:  # pragma: no cover - defensive broker outage guard
        logger.warning(
            "Outbox wake-up nudge skipped (%s); beat sweep will recover.",
            exc.__class__.__name__,
        )


def enqueue_outbox_event(
    *,
    event_type: str,
    dedupe_key: str,
    payload: dict[str, object] | None = None,
    application: JobApplication | None = None,
    organization: object | None = None,
    job: object | None = None,
) -> ApplicationOutboxEvent:
    """Persist a durable transactional outbox event inside the active atomic transaction."""
    event, created = ApplicationOutboxEvent.objects.get_or_create(
        dedupe_key=dedupe_key[:128],
        defaults={
            "application": application,
            "organization": organization,
            "job": job,
            "event_type": event_type,
            "payload": payload or {},
            "status": OutboxEventStatus.PENDING,
        },
    )
    if created:
        transaction.on_commit(_schedule_outbox_drain_safe)
    return event


def _build_org_moderation_plans(event: ApplicationOutboxEvent) -> list[PlannedNotification]:
    org = event.organization
    if org is None:
        return []
    payload = event.payload if isinstance(event.payload, dict) else {}
    org_url = _canonical_frontend_url("/employer")
    recipients = _get_authorized_employer_users(
        organization_id=org.id,
        allowed_roles=EMPLOYER_OFFER_ROLES,
        exclude_inactive_orgs=False,
    )
    if not recipients:
        logger.warning(
            "Outbox event=%s type=%s resolved 0 eligible recipients.",
            event.id,
            event.event_type,
        )
        return []

    if event.event_type == OutboxEventType.ORGANIZATION_APPROVED:
        subject = f"Organization verified: {org.name}"
        summary_line = f"{org.name} has been verified on GANTAV."
        detail_rows: tuple[tuple[str, str], ...] = (
            ("Organization", org.name),
            ("Status", "Verified"),
        )
        footer_note = "You can now publish jobs publicly on GANTAV."
        template_key = "organization_approved"
    elif event.event_type == OutboxEventType.ORGANIZATION_REJECTED:
        reason = str(payload.get("reason") or org.rejection_reason or "").strip()
        subject = f"Organization verification update: {org.name}"
        summary_line = f"Your verification review for {org.name} was not approved."
        rows: list[tuple[str, str]] = [
            ("Organization", org.name),
            ("Status", "Rejected"),
        ]
        if reason:
            rows.append(("Review Note", reason[:300]))
        detail_rows = tuple(rows)
        footer_note = "Update your organization profile details and resubmit for verification when ready."
        template_key = "organization_rejected"
    elif event.event_type == OutboxEventType.ORGANIZATION_SUSPENDED:
        reason = str(payload.get("reason") or org.suspension_reason or "").strip()
        subject = f"Organization suspended: {org.name}"
        summary_line = f"{org.name} has been suspended on GANTAV."
        rows = [
            ("Organization", org.name),
            ("Status", "Suspended"),
        ]
        if reason:
            rows.append(("Reason", reason[:300]))
        detail_rows = tuple(rows)
        footer_note = "Public job listings and recruitment actions are paused while suspended."
        template_key = "organization_suspended"
    elif event.event_type == OutboxEventType.ORGANIZATION_REINSTATED:
        restored = str(payload.get("to_status") or org.verification_status).replace("_", " ").title()
        subject = f"Organization reinstated: {org.name}"
        summary_line = f"The suspension on {org.name} has been lifted."
        detail_rows = (
            ("Organization", org.name),
            ("Current Status", restored),
        )
        footer_note = "Sign in to GANTAV to review your organization workspace."
        template_key = "organization_reinstated"
    elif event.event_type == OutboxEventType.EMPLOYER_INVITATION_ACCEPTED:
        accepted_email = str(payload.get("accepted_by_email") or "").strip()
        accepted_role = str(payload.get("role") or "RECRUITER")
        subject = f"Team invitation accepted: {org.name}"
        summary_line = f"{accepted_email or 'A team member'} joined {org.name} as {accepted_role}."
        detail_rows = (
            ("Organization", org.name),
            ("Member", accepted_email or "Verified Employer"),
            ("Role", accepted_role),
        )
        footer_note = "Review team memberships in your GANTAV Employer workspace."
        template_key = "employer_invitation_accepted"
        org_url = _canonical_frontend_url("/employer/team")
    else:
        return []

    return [
        PlannedNotification(
            recipient_user=emp_user,
            template_key=template_key,
            subject=subject,
            summary_line=summary_line,
            detail_rows=detail_rows,
            action_label="Open Employer Workspace",
            action_url=org_url,
            footer_note=footer_note,
            preference_field="",  # Mandatory organization & moderation notification
        )
        for emp_user in recipients
    ]


def _build_job_moderation_plans(event: ApplicationOutboxEvent) -> list[PlannedNotification]:
    job = event.job
    if job is None:
        return []
    org = job.organization
    payload = event.payload if isinstance(event.payload, dict) else {}
    job_url = _canonical_frontend_url(f"/employer/jobs/{job.id}")

    exclude_inactive_orgs = event.event_type != OutboxEventType.JOB_MODERATION_REJECTED
    recipients = _get_authorized_employer_users(
        organization_id=org.id,
        allowed_roles=EMPLOYER_OFFER_ROLES,
        exclude_inactive_orgs=exclude_inactive_orgs,
    )
    seen_ids = {u.id for u in recipients}

    creator = getattr(job, "created_by", None)
    org_eligible_for_creator = (
        not exclude_inactive_orgs
        or org.verification_status
        not in (
            OrganizationVerificationStatus.REJECTED,
            OrganizationVerificationStatus.SUSPENDED,
        )
    )
    if (
        creator is not None
        and org_eligible_for_creator
        and creator.id not in seen_ids
        and _is_eligible_user(creator)
        and EmployerMembership.objects.filter(
            user_id=creator.id,
            organization_id=org.id,
            is_active=True,
        ).exists()
    ):
        recipients.append(creator)
        seen_ids.add(creator.id)

    if not recipients:
        logger.warning(
            "Outbox event=%s type=%s resolved 0 eligible recipients.",
            event.id,
            event.event_type,
        )
        return []

    if event.event_type == OutboxEventType.JOB_MODERATION_APPROVED:
        subject = f"Job posting approved: {job.title}"
        summary_line = f"Your job posting '{job.title}' for {org.name} has been approved."
        detail_rows: tuple[tuple[str, str], ...] = (
            ("Position", job.title),
            ("Organization", org.name),
            ("Status", "Published"),
        )
        footer_note = "Your job posting is now live on GANTAV."
        template_key = "job_moderation_approved"
    elif event.event_type == OutboxEventType.JOB_MODERATION_REJECTED:
        reason = str(payload.get("reason") or job.rejection_reason or "").strip()
        subject = f"Job posting requires updates: {job.title}"
        summary_line = f"Your job posting '{job.title}' for {org.name} was not approved."
        rows: list[tuple[str, str]] = [
            ("Position", job.title),
            ("Organization", org.name),
            ("Status", "Rejected"),
        ]
        if reason:
            rows.append(("Review Note", reason[:300]))
        detail_rows = tuple(rows)
        footer_note = "Edit the job posting to address the review note and resubmit."
        template_key = "job_moderation_rejected"
    else:
        return []

    return [
        PlannedNotification(
            recipient_user=emp_user,
            template_key=template_key,
            subject=subject,
            summary_line=summary_line,
            detail_rows=detail_rows,
            action_label="View Job Posting",
            action_url=job_url,
            footer_note=footer_note,
            preference_field="",  # Mandatory organization & moderation notification
        )
        for emp_user in recipients
    ]


def _build_plans_for_event(event: ApplicationOutboxEvent) -> list[PlannedNotification]:
    """Resolve notification plans strictly from authoritative PostgreSQL domain records."""
    if event.event_type in ORGANIZATION_OUTBOX_EVENT_TYPES:
        return _build_org_moderation_plans(event)

    if event.event_type in JOB_MODERATION_OUTBOX_EVENT_TYPES:
        return _build_job_moderation_plans(event)

    app = event.application
    if app is None:
        return []
    job = app.job
    org = job.organization
    candidate_user = app.candidate_profile.user
    seeker_url = _canonical_frontend_url(f"/seeker/applications/{app.id}")
    employer_url = _canonical_frontend_url(f"/employer/applications/{app.id}")
    payload = event.payload if isinstance(event.payload, dict) else {}

    if event.event_type == OutboxEventType.CV_CONSENT_GRANTED:
        return []

    if event.event_type == OutboxEventType.APPLICATION_SUBMITTED:
        plans: list[PlannedNotification] = []
        if _is_eligible_user(candidate_user):
            plans.append(
                PlannedNotification(
                    recipient_user=candidate_user,
                    template_key="application_submitted_candidate",
                    subject=f"Application received for {job.title}",
                    summary_line=f"Your application for {job.title} at {org.name} has been submitted.",
                    detail_rows=(
                        ("Position", job.title),
                        ("Organization", org.name),
                        ("Status", "Submitted"),
                    ),
                    action_label="View Your Application",
                    action_url=seeker_url,
                )
            )
        for emp_user in _get_authorized_employer_users(
            organization_id=org.id,
            allowed_roles=EMPLOYER_ALERT_ROLES,
        ):
            plans.append(
                PlannedNotification(
                    recipient_user=emp_user,
                    template_key="application_submitted_employer",
                    subject=f"New application for {job.title}",
                    summary_line=f"A candidate has submitted a new application for {job.title} at {org.name}.",
                    detail_rows=(
                        ("Position", job.title),
                        ("Organization", org.name),
                    ),
                    action_label="Review Application",
                    action_url=employer_url,
                    footer_note="Sign in to GANTAV to review the candidate profile and authorized documents.",
                    preference_field="email_new_applications",
                )
            )
        return plans

    if event.event_type == OutboxEventType.APPLICATION_STATUS_CHANGED:
        to_status = str(payload.get("to_status") or app.status)
        if to_status not in CANDIDATE_NOTIFY_STATUSES or not _is_eligible_user(candidate_user):
            return []
        readable_status = to_status.replace("_", " ").title()
        return [
            PlannedNotification(
                recipient_user=candidate_user,
                template_key="application_status_changed",
                subject=f"Application update for {job.title}",
                summary_line=f"Your application for {job.title} at {org.name} has been updated.",
                detail_rows=(
                    ("Position", job.title),
                    ("Organization", org.name),
                    ("Current Status", readable_status),
                ),
                action_label="View Application Status",
                action_url=seeker_url,
                preference_field="email_application_updates",
            )
        ]

    if event.event_type == OutboxEventType.APPLICATION_WITHDRAWN:
        return [
            PlannedNotification(
                recipient_user=emp_user,
                template_key="application_withdrawn",
                subject=f"Application withdrawn for {job.title}",
                summary_line=f"A candidate has withdrawn their application for {job.title} at {org.name}.",
                detail_rows=(
                    ("Position", job.title),
                    ("Organization", org.name),
                    ("Status", "Withdrawn"),
                ),
                action_label="View Application",
                action_url=employer_url,
                preference_field="email_application_updates",
            )
            for emp_user in _get_authorized_employer_users(
                organization_id=org.id,
                allowed_roles=EMPLOYER_ALERT_ROLES,
            )
        ]

    if event.event_type == OutboxEventType.CV_CONSENT_REVOKED:
        # Suppress redundant email when application is already withdrawn or rejected.
        if app.status in (ApplicationStatus.WITHDRAWN, ApplicationStatus.REJECTED):
            return []
        return [
            PlannedNotification(
                recipient_user=emp_user,
                template_key="cv_consent_revoked",
                subject=f"CV access updated for {job.title}",
                summary_line=(
                    f"A candidate has updated CV-sharing consent for an active application to {job.title}."
                ),
                detail_rows=(
                    ("Position", job.title),
                    ("Organization", org.name),
                ),
                action_label="View Application",
                action_url=employer_url,
                footer_note="CV downloads for this application are no longer authorized.",
                preference_field="email_application_updates",
            )
            for emp_user in _get_authorized_employer_users(
                organization_id=org.id,
                allowed_roles=EMPLOYER_ALERT_ROLES,
            )
        ]

    if event.event_type in (OutboxEventType.INTERVIEW_SCHEDULED, OutboxEventType.INTERVIEW_UPDATED):
        if not _is_eligible_user(candidate_user):
            return []
        interview_id = payload.get("interview_id")
        if not interview_id:
            return []
        interview = (
            ApplicationInterview.objects.filter(id=interview_id, application_id=app.id).first()
        )
        if interview is None:
            return []
        is_cancelled = (
            payload.get("action") == "CANCELLED"
            or interview.status == InterviewStatus.CANCELLED
        )
        if event.event_type == OutboxEventType.INTERVIEW_SCHEDULED:
            template_key = "interview_scheduled"
            subject = f"Interview scheduled for {job.title}"
            summary = f"{org.name} has scheduled an interview for your {job.title} application."
        elif is_cancelled:
            template_key = "interview_cancelled"
            subject = f"Interview cancelled for {job.title}"
            summary = f"An interview for your {job.title} application at {org.name} has been cancelled."
        else:
            template_key = "interview_rescheduled"
            subject = f"Interview updated for {job.title}"
            summary = f"Details for your {job.title} interview at {org.name} have been updated."
        rows = [
            ("Position", job.title),
            ("Organization", org.name),
            ("Stage", interview.stage_name),
            ("Mode", interview.get_mode_display()),
            ("Schedule", _format_interview_window(interview)),
        ]
        return [
            PlannedNotification(
                recipient_user=candidate_user,
                template_key=template_key,
                subject=subject,
                summary_line=summary,
                detail_rows=tuple(rows),
                action_label="View Interview Details",
                action_url=seeker_url,
                footer_note="Sign in to GANTAV to view meeting instructions.",
            )
        ]

    if event.event_type in (
        OutboxEventType.OFFER_ISSUED,
        OutboxEventType.OFFER_WITHDRAWN,
        OutboxEventType.OFFER_ACCEPTED,
        OutboxEventType.OFFER_DECLINED,
    ):
        offer_id = payload.get("offer_id")
        if not offer_id:
            return []
        offer = ApplicationOffer.objects.filter(id=offer_id, application_id=app.id).first()
        if offer is None:
            return []

        if event.event_type == OutboxEventType.OFFER_ISSUED:
            if offer.issued_at is None or not _is_eligible_user(candidate_user):
                return []
            return [
                PlannedNotification(
                    recipient_user=candidate_user,
                    template_key="offer_issued",
                    subject=f"Formal offer received for {job.title}",
                    summary_line=f"{org.name} has issued a formal employment offer for {job.title}.",
                    detail_rows=(
                        ("Position", job.title),
                        ("Organization", org.name),
                    ),
                    action_label="Review Offer",
                    action_url=seeker_url,
                    footer_note="Sign in to GANTAV to review offer details and respond.",
                )
            ]

        if event.event_type == OutboxEventType.OFFER_WITHDRAWN:
            # Defense in depth: never notify a candidate about an unissued DRAFT offer.
            if offer.issued_at is None or not _is_eligible_user(candidate_user):
                return []
            return [
                PlannedNotification(
                    recipient_user=candidate_user,
                    template_key="offer_withdrawn",
                    subject=f"Offer update for {job.title}",
                    summary_line=f"The formal employment offer for {job.title} at {org.name} has been withdrawn.",
                    detail_rows=(
                        ("Position", job.title),
                        ("Organization", org.name),
                    ),
                    action_label="View Application",
                    action_url=seeker_url,
                )
            ]

        if event.event_type == OutboxEventType.OFFER_ACCEPTED:
            plans = []
            if _is_eligible_user(candidate_user):
                plans.append(
                    PlannedNotification(
                        recipient_user=candidate_user,
                        template_key="offer_accepted",
                        subject=f"Offer acceptance confirmed for {job.title}",
                        summary_line=f"You have accepted the formal offer for {job.title} at {org.name}.",
                        detail_rows=(
                            ("Position", job.title),
                            ("Organization", org.name),
                            ("Status", "Hired"),
                        ),
                        action_label="View Application",
                        action_url=seeker_url,
                    )
                )
            for emp_user in _get_authorized_employer_users(
                organization_id=org.id,
                allowed_roles=EMPLOYER_OFFER_ROLES,
            ):
                plans.append(
                    PlannedNotification(
                        recipient_user=emp_user,
                        template_key="offer_accepted",
                        subject=f"Offer accepted for {job.title}",
                        summary_line=f"The candidate has accepted the formal employment offer for {job.title}.",
                        detail_rows=(
                            ("Position", job.title),
                            ("Organization", org.name),
                            ("Status", "Hired"),
                        ),
                        action_label="View Application",
                        action_url=employer_url,
                    )
                )
            return plans

        if event.event_type == OutboxEventType.OFFER_DECLINED:
            return [
                PlannedNotification(
                    recipient_user=emp_user,
                    template_key="offer_declined",
                    subject=f"Offer declined for {job.title}",
                    summary_line=f"The candidate has declined the formal employment offer for {job.title}.",
                    detail_rows=(
                        ("Position", job.title),
                        ("Organization", org.name),
                    ),
                    action_label="View Application",
                    action_url=employer_url,
                )
                for emp_user in _get_authorized_employer_users(
                    organization_id=org.id,
                    allowed_roles=EMPLOYER_OFFER_ROLES,
                )
            ]

    return []


def generate_claim_token(worker_prefix: str | None = None) -> str:
    """Generate a unique per-claim token containing a full canonical UUID4 (36 chars).

    Preserves sanitized worker-prefix diagnostics while fitting within `locked_by` (128 chars).
    Tokens are internal fencing identifiers and must never be logged or exposed to users/admin.
    """
    prefix = (worker_prefix or f"worker:{socket.gethostname()}").strip()[:91]
    return f"{prefix}:{uuid.uuid4()}"


MAX_OUTBOX_CLAIM_SWEEPS = 50


def claim_due_outbox_events(
    *,
    batch_size: int = 15,
    worker_id: str | None = None,
    max_attempts: int | None = None,
) -> list[UUID]:
    """Atomically claim due PENDING, expired-lease PROCESSING, and legacy null-lease events.

    Uses PostgreSQL SELECT FOR UPDATE SKIP LOCKED and commits immediately so no DB row
    locks are held during Brevo network requests. Enforces `OUTBOX_MAX_ATTEMPTS` atomically
    under the row lock: abandoned PROCESSING (or due) events already at or above
    `max_attempts` are transitioned directly to DEAD_LETTER without incrementing `attempts`,
    clearing claim ownership and lease fields, while continuing to claim healthy siblings.
    """
    effective_batch = max(1, min(int(batch_size), 50))
    lease_seconds = max(30, int(getattr(settings, "OUTBOX_LEASE_SECONDS", 180)))
    effective_max_attempts = max(
        1,
        int(
            max_attempts
            if max_attempts is not None
            else getattr(settings, "OUTBOX_MAX_ATTEMPTS", 5)
        ),
    )
    owner = worker_id[:128] if worker_id else generate_claim_token()

    claimed_ids: list[UUID] = []

    for _ in range(MAX_OUTBOX_CLAIM_SWEEPS):
        remaining = effective_batch - len(claimed_ids)
        if remaining <= 0:
            break

        with transaction.atomic():
            now = timezone.now()
            lease_until = now + timedelta(seconds=lease_seconds)
            due_qs = (
                ApplicationOutboxEvent.objects.select_for_update(skip_locked=True)
                .filter(
                    Q(status=OutboxEventStatus.PENDING, next_attempt_at__isnull=True)
                    | Q(status=OutboxEventStatus.PENDING, next_attempt_at__lte=now)
                    | Q(status=OutboxEventStatus.PROCESSING, lease_expires_at__lt=now)
                    | Q(status=OutboxEventStatus.PROCESSING, lease_expires_at__isnull=True)
                )
                .order_by("created_at")[:remaining]
            )
            rows = list(due_qs)
            if not rows:
                break

            for event in rows:
                if event.attempts >= effective_max_attempts:
                    reason = (
                        "OUTBOX_CRASH_RECOVERY_MAX_ATTEMPTS: Exceeded max attempts after repeated worker crashes."
                        if event.status == OutboxEventStatus.PROCESSING
                        else "OUTBOX_MAX_ATTEMPTS_EXCEEDED: Exceeded maximum delivery attempts."
                    )
                    event.status = OutboxEventStatus.DEAD_LETTER
                    event.processed_at = now
                    event.locked_at = None
                    event.lease_expires_at = None
                    event.locked_by = ""
                    event.next_attempt_at = None
                    event.last_error = reason[:255]
                    event.save(
                        update_fields=[
                            "status",
                            "processed_at",
                            "locked_at",
                            "lease_expires_at",
                            "locked_by",
                            "next_attempt_at",
                            "last_error",
                            "updated_at",
                        ]
                    )
                    logger.warning(
                        "Dead-lettered exhausted outbox event during claim: event_id=%s attempts=%d",
                        event.id,
                        event.attempts,
                    )
                    continue

                event.status = OutboxEventStatus.PROCESSING
                event.locked_at = now
                event.lease_expires_at = lease_until
                event.locked_by = owner
                event.attempts = event.attempts + 1
                event.save(
                    update_fields=[
                        "status",
                        "locked_at",
                        "lease_expires_at",
                        "locked_by",
                        "attempts",
                        "updated_at",
                    ]
                )
                claimed_ids.append(event.id)

    return claimed_ids


def _render_notification(plan: PlannedNotification) -> tuple[str, str]:
    context = {
        "subject": plan.subject,
        "recipient_name": plan.recipient_user.full_name or "there",
        "summary_line": plan.summary_line,
        "detail_rows": plan.detail_rows,
        "action_label": plan.action_label,
        "action_url": plan.action_url,
        "footer_note": plan.footer_note,
    }
    html_content = render_to_string("notifications/emails/notification.html", context)
    text_content = render_to_string("notifications/emails/notification.txt", context)
    return html_content, text_content


def process_claimed_outbox_event(
    event_id: UUID,
    *,
    expected_worker_id: str,
) -> str:
    """Process one already-claimed outbox event with mandatory lease-ownership fencing.

    Requires a nonblank `expected_worker_id` claim token obtained from `claim_due_outbox_events()`.
    Verifies claim ownership and unexpired lease before dispatching and again atomically under
    row lock during finalization so no unfenced or stale worker can ever mutate event state.
    """
    if not isinstance(expected_worker_id, str) or not expected_worker_id.strip():
        logger.warning("Aborting outbox processing for event=%s: missing or blank claim token.", event_id)
        return "LEASE_LOST"

    event = (
        ApplicationOutboxEvent.objects.select_related(
            "application",
            "application__job",
            "application__job__organization",
            "application__candidate_profile",
            "application__candidate_profile__user",
            "organization",
            "job",
            "job__organization",
            "job__created_by",
        )
        .filter(id=event_id)
        .first()
    )
    now = timezone.now()
    if event is None or event.status != OutboxEventStatus.PROCESSING:
        return "SKIPPED"
    if not event.locked_by or not event.locked_by.strip() or event.locked_by != expected_worker_id:
        logger.warning("Aborting outbox processing for event=%s: lease owned by another worker.", event_id)
        return "LEASE_LOST"
    if event.lease_expires_at is None or event.lease_expires_at <= now:
        logger.warning("Aborting outbox processing for event=%s: lease expired.", event_id)
        return "LEASE_LOST"

    if event.event_type in (
        OutboxEventType.EMPLOYER_INVITATION_SENT,
        OutboxEventType.EMPLOYER_INVITATION_RESENT,
        OutboxEventType.EMPLOYER_INVITATION_REVOKED,
    ):
        from apps.employers.outbox_delivery import deliver_employer_invitation_outbox_event

        try:
            deliver_employer_invitation_outbox_event(event)
            return "SENT"
        except (RetryableEmailError, EmailConfigurationError, EmailDeliveryError) as exc:
            event.attempt_count += 1
            event.last_error = str(exc)[:500]
            if event.attempt_count >= event.max_attempts:
                event.status = OutboxEventStatus.DEAD_LETTER
            else:
                event.status = OutboxEventStatus.PENDING
                event.next_attempt_at = compute_next_attempt_at(
                    attempt_number=event.attempt_count, now=timezone.now()
                )
            event.locked_by = ""
            event.lease_expires_at = None
            event.save(
                update_fields=[
                    "attempt_count",
                    "last_error",
                    "status",
                    "next_attempt_at",
                    "locked_by",
                    "lease_expires_at",
                    "updated_at",
                ]
            )
            return "FAILED"

    plans = _build_plans_for_event(event)
    has_retryable_failure = False
    has_permanent_failure = False
    has_config_failure = False
    max_retry_after: int | None = None
    last_error_summary = ""

    for plan in plans:
        if timezone.now() >= event.lease_expires_at:
            logger.warning("Stopping recipient loop for event=%s: lease expired mid-event.", event_id)
            return "LEASE_LOST"

        delivery, _ = NotificationDelivery.objects.get_or_create(
            outbox_event=event,
            recipient_user=plan.recipient_user,
            channel=NotificationChannel.EMAIL,
            defaults={
                "template_key": plan.template_key,
                "status": NotificationDeliveryStatus.PENDING,
            },
        )
        if delivery.status in (
            NotificationDeliveryStatus.SENT,
            NotificationDeliveryStatus.SKIPPED,
            NotificationDeliveryStatus.SUPPRESSED,
        ):
            continue
        if delivery.status == NotificationDeliveryStatus.FAILED:
            # Permanently failed recipient deliveries must not be resubmitted automatically.
            has_permanent_failure = True
            if not last_error_summary and delivery.last_error:
                last_error_summary = delivery.last_error
            continue

        # 1. Address-level suppression ALWAYS overrides preferences AND mandatory categories.
        active_suppression = get_active_suppression(plan.recipient_user.email)
        if active_suppression is not None:
            reason_code = f"SUPPRESSED_{active_suppression.reason or 'ACTIVE'}"[:64]
            delivery.status = NotificationDeliveryStatus.SUPPRESSED
            delivery.error_code = reason_code
            delivery.last_error = f"Recipient address suppressed ({active_suppression.reason or 'ACTIVE'})."[:255]
            delivery.save(update_fields=["status", "error_code", "last_error", "updated_at"])
            continue

        # 2. Optional user preference check at dispatch time (mandatory plans have preference_field="").
        if not _user_preference_allows(plan.recipient_user, plan.preference_field):
            delivery.status = NotificationDeliveryStatus.SKIPPED
            delivery.error_code = "PREFERENCE_DISABLED"
            delivery.save(update_fields=["status", "error_code", "updated_at"])
            continue

        html_content, text_content = _render_notification(plan)
        try:
            result = send_transactional_email(
                recipient_email=plan.recipient_user.email,
                recipient_name=plan.recipient_user.full_name,
                subject=plan.subject,
                html_content=html_content,
                text_content=text_content,
                delivery_id=str(delivery.id),
                tags=[plan.template_key],
            )
        except EmailSuppressedError as exc:
            delivery.status = NotificationDeliveryStatus.SUPPRESSED
            delivery.error_code = exc.error_code[:64]
            delivery.last_error = str(exc)[:255]
            delivery.save(update_fields=["status", "error_code", "last_error", "updated_at"])
        except EmailConfigurationError as exc:
            has_retryable_failure = True
            has_config_failure = True
            if exc.retry_after_seconds is not None:
                max_retry_after = max(max_retry_after or 0, exc.retry_after_seconds)
            last_error_summary = f"{exc.error_code}: {exc}"[:255]
            delivery.attempts += 1
            delivery.error_code = exc.error_code[:64]
            delivery.last_error = last_error_summary
            delivery.save(update_fields=["attempts", "error_code", "last_error", "updated_at"])
            # Stop hammering Brevo for remaining recipients when credentials/config are invalid.
            break
        except RetryableEmailError as exc:
            has_retryable_failure = True
            if exc.retry_after_seconds is not None:
                max_retry_after = max(max_retry_after or 0, exc.retry_after_seconds)
            last_error_summary = f"{exc.error_code}: {exc}"[:255]
            delivery.attempts += 1
            delivery.error_code = exc.error_code[:64]
            delivery.last_error = last_error_summary
            delivery.save(update_fields=["attempts", "error_code", "last_error", "updated_at"])
        except (PermanentEmailError, EmailDeliveryError) as exc:
            has_permanent_failure = True
            last_error_summary = f"{exc.error_code}: {exc}"[:255]
            delivery.attempts += 1
            delivery.status = NotificationDeliveryStatus.FAILED
            delivery.error_code = exc.error_code[:64]
            delivery.last_error = last_error_summary
            delivery.save(
                update_fields=["attempts", "status", "error_code", "last_error", "updated_at"]
            )
        else:
            delivery.attempts += 1
            delivery.status = NotificationDeliveryStatus.SENT
            delivery.provider_message_id = result.provider_message_id[:128]
            delivery.provider_status = ProviderDeliveryStatus.ACCEPTED
            delivery.error_code = ""
            delivery.last_error = ""
            delivery.sent_at = timezone.now()
            delivery.save(
                update_fields=[
                    "attempts",
                    "status",
                    "provider_message_id",
                    "provider_status",
                    "error_code",
                    "last_error",
                    "sent_at",
                    "updated_at",
                ]
            )

    max_attempts = max(1, int(getattr(settings, "OUTBOX_MAX_ATTEMPTS", 5)))

    with transaction.atomic():
        finalize_now = timezone.now()
        locked_event = ApplicationOutboxEvent.objects.select_for_update().filter(pk=event.id).first()
        # Strict atomic lease-ownership & unexpired-lease fencing for every worker-owned mutation.
        if locked_event is None or locked_event.status != OutboxEventStatus.PROCESSING:
            logger.warning("Stale worker aborted finalization for event=%s: event no longer PROCESSING.", event.id)
            return "LEASE_LOST"
        if (
            not locked_event.locked_by
            or not locked_event.locked_by.strip()
            or locked_event.locked_by != expected_worker_id
        ):
            logger.warning("Stale worker aborted finalization for event=%s: lease reassigned.", event.id)
            return "LEASE_LOST"
        if locked_event.lease_expires_at is None or locked_event.lease_expires_at <= finalize_now:
            logger.warning("Stale worker aborted finalization for event=%s: lease expired.", event.id)
            return "LEASE_LOST"

        if not has_retryable_failure and not has_permanent_failure:
            locked_event.status = OutboxEventStatus.SENT
            locked_event.processed_at = finalize_now
            locked_event.locked_at = None
            locked_event.lease_expires_at = None
            locked_event.locked_by = ""
            locked_event.next_attempt_at = None
            locked_event.last_error = ""
            final_state = OutboxEventStatus.SENT
        elif has_retryable_failure and locked_event.attempts < max_attempts:
            locked_event.status = OutboxEventStatus.PENDING
            locked_event.locked_at = None
            locked_event.lease_expires_at = None
            locked_event.locked_by = ""
            locked_event.next_attempt_at = compute_next_attempt_at(
                attempt_number=locked_event.attempts,
                now=finalize_now,
                retry_after_seconds=max_retry_after,
            )
            locked_event.last_error = last_error_summary
            final_state = "CONFIG_PAUSED" if has_config_failure else OutboxEventStatus.PENDING
        else:
            locked_event.status = OutboxEventStatus.DEAD_LETTER
            locked_event.processed_at = finalize_now
            locked_event.locked_at = None
            locked_event.lease_expires_at = None
            locked_event.locked_by = ""
            locked_event.next_attempt_at = None
            locked_event.last_error = last_error_summary
            final_state = OutboxEventStatus.DEAD_LETTER

        locked_event.save(
            update_fields=[
                "status",
                "processed_at",
                "locked_at",
                "lease_expires_at",
                "locked_by",
                "next_attempt_at",
                "last_error",
                "updated_at",
            ]
        )
        return final_state


def drain_application_outbox(
    *,
    batch_size: int | None = None,
    worker_id: str | None = None,
    time_budget_seconds: float | None = None,
) -> dict[str, int]:
    """Claim and process events one-by-one up to `batch_size` within a bounded time budget.

    Claiming one event immediately before processing gives every event its own full lease
    window and prevents batch starvation, while pausing immediately on configuration errors.
    """
    max_events = max(
        1,
        min(
            batch_size if batch_size is not None else int(getattr(settings, "OUTBOX_DRAIN_BATCH_SIZE", 15)),
            50,
        ),
    )
    budget = (
        float(time_budget_seconds)
        if time_budget_seconds is not None
        else float(getattr(settings, "OUTBOX_DRAIN_TIME_BUDGET_SECONDS", 90))
    )
    base_worker = (worker_id or f"worker:{socket.gethostname()}")[:96]
    started = time.monotonic()

    counts = {
        "claimed": 0,
        "sent": 0,
        "retried": 0,
        "dead_letter": 0,
        "skipped": 0,
        "lease_lost": 0,
        "config_paused": 0,
    }

    for _ in range(max_events):
        if time.monotonic() - started >= budget:
            break
        claim_token = generate_claim_token(base_worker)
        claimed_ids = claim_due_outbox_events(batch_size=1, worker_id=claim_token)
        if not claimed_ids:
            break
        counts["claimed"] += 1
        outcome = process_claimed_outbox_event(claimed_ids[0], expected_worker_id=claim_token)
        if outcome == OutboxEventStatus.SENT:
            counts["sent"] += 1
        elif outcome == OutboxEventStatus.PENDING:
            counts["retried"] += 1
        elif outcome == "CONFIG_PAUSED":
            counts["retried"] += 1
            counts["config_paused"] += 1
            # Pause remaining drain cycle to avoid hammering Brevo with invalid credentials.
            break
        elif outcome == OutboxEventStatus.DEAD_LETTER:
            counts["dead_letter"] += 1
        elif outcome == "LEASE_LOST":
            counts["lease_lost"] += 1
        else:
            counts["skipped"] += 1

    logger.info(
        "Outbox drain batch completed: claimed=%d sent=%d retried=%d dead_letter=%d lease_lost=%d config_paused=%d",
        counts["claimed"],
        counts["sent"],
        counts["retried"],
        counts["dead_letter"],
        counts["lease_lost"],
        counts["config_paused"],
    )
    return counts
