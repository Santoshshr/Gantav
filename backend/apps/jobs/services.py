"""Centralized job lifecycle state machine, search indexing, validation, and expiry services."""
from __future__ import annotations

import hashlib
import logging
from datetime import timedelta
from uuid import UUID

from django.contrib.postgres.search import SearchVector
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import F, Q, Value
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.text import slugify

from apps.accounts.models import User, UserRole
from apps.applications.constants import OutboxEventType
from apps.core.admin import is_authorized_superadmin
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    OrganizationVerificationStatus,
)
from apps.jobs.models import (
    JobPosting,
    JobStatus,
    JobStatusHistory,
    Skill,
    SkillOrigin,
    SkillSuggestion,
    SkillSuggestionStatus,
    WorkplaceType,
    generate_unique_job_slug,
)
from apps.jobs.permissions import JOB_ARCHIVER_ROLES
from apps.locations.models import District, Municipality, Province

logger = logging.getLogger(__name__)

EDITABLE_JOB_STATUSES = {
    JobStatus.DRAFT,
    JobStatus.REJECTED,
    JobStatus.PAUSED,
    JobStatus.PUBLISHED,
}

DEFAULT_PUBLICATION_DAYS = 30
VIEW_DEDUPE_TTL_SECONDS = 60 * 30  # 30 minutes per viewer per job


class JobDomainError(Exception):
    """Raised when a job validation or lifecycle invariant fails."""


class JobTransitionError(JobDomainError):
    """Raised when an invalid job state transition is attempted."""


def validate_location_hierarchy(
    *,
    province: Province | None,
    district: District | None,
    municipality: Municipality | None,
) -> tuple[Province | None, District | None, Municipality | None]:
    """Ensure Municipality -> District -> Province hierarchy is consistent and auto-fill parents."""
    if municipality is not None:
        muni_district = municipality.district
        if district is not None and district.id != muni_district.id:
            raise JobDomainError("Selected municipality does not belong to the selected district.")
        district = muni_district

    if district is not None:
        dist_province = district.province
        if province is not None and province.id != dist_province.id:
            raise JobDomainError("Selected district does not belong to the selected province.")
        province = dist_province

    return province, district, municipality


_SKILL_SLUG_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("++", "-plus-plus-"),
    ("+", "-plus-"),
    ("#", "-sharp-"),
    ("&", "-and-"),
    ("@", "-at-"),
    (".", "-dot-"),
    ("/", "-"),
)
MAX_SKILL_SLUG_ATTEMPTS = 6


def normalize_skill_name(raw: str) -> str:
    """Trim and collapse internal whitespace into single spaces."""
    return " ".join((raw or "").strip().split())


def build_skill_slug(normalized_name: str, *, attempt: int = 0) -> str:
    """Build a deterministic, symbol-aware slug <= 100 chars for a normalized skill name."""
    cleaned = normalize_skill_name(normalized_name)
    digest = hashlib.sha256(cleaned.lower().encode("utf-8")).hexdigest()
    transformed = cleaned
    for token, replacement in _SKILL_SLUG_REPLACEMENTS:
        transformed = transformed.replace(token, replacement)
    base = slugify(transformed)[:88]
    if not base:
        base = f"skill-{digest[:10]}"
    if attempt == 0:
        return base[:100]
    if attempt == 1:
        return f"{base[:91]}-{digest[:8]}"
    return f"{base[:89]}-{digest[:8]}-{attempt}"


def find_skill_by_canonical_name(
    cleaned: str,
    *,
    for_update: bool = False,
    exclude_pk: UUID | None = None,
) -> Skill | None:
    """Look up a Skill using PostgreSQL Lower('name') matching unique_skill_name_ci."""
    qs = Skill.objects.annotate(_name_lower=Lower("name")).filter(_name_lower=Lower(Value(cleaned)))
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if for_update:
        qs = qs.select_for_update(no_key=True)
    return qs.first()


def resolve_or_create_canonical_skill(
    raw_name: str,
    *,
    create_origin: str,
    create_selectable: bool,
    promote_selectable: bool = False,
) -> tuple[Skill, bool]:
    """Single canonical writer for resolving or creating a jobs.Skill row.

    Must be called inside an active transaction.atomic() block. Preserves existing
    Skill id, slug, and provenance on reuse, and uses nested savepoints to recover
    cleanly from concurrent unique_skill_name_ci or slug collisions.
    """
    cleaned = normalize_skill_name(raw_name)
    if not cleaned or len(cleaned) > 80:
        raise JobDomainError("Skill name must be between 1 and 80 characters.")

    existing = find_skill_by_canonical_name(cleaned, for_update=promote_selectable)
    if existing is not None:
        if promote_selectable and not existing.is_candidate_selectable:
            existing.is_candidate_selectable = True
            existing.save(update_fields=["is_candidate_selectable", "updated_at"])
        return existing, False

    for attempt in range(MAX_SKILL_SLUG_ATTEMPTS):
        candidate_slug = build_skill_slug(cleaned, attempt=attempt)
        try:
            with transaction.atomic():
                created = Skill.objects.create(
                    name=cleaned,
                    slug=candidate_slug,
                    origin=create_origin,
                    is_candidate_selectable=create_selectable,
                )
                return created, True
        except IntegrityError:
            matched = find_skill_by_canonical_name(cleaned, for_update=promote_selectable)
            if matched is not None:
                if promote_selectable and not matched.is_candidate_selectable:
                    matched.is_candidate_selectable = True
                    matched.save(update_fields=["is_candidate_selectable", "updated_at"])
                return matched, False
            # Otherwise the IntegrityError was a slug collision with a distinct Skill name; retry suffix.

    raise JobDomainError("Unable to resolve a unique slug for this skill.")


@transaction.atomic
def update_canonical_skill(
    *,
    skill_id: UUID,
    name: str,
    is_candidate_selectable: bool,
) -> Skill:
    """Update an existing canonical Skill's name/selectability without changing id, slug, or origin."""
    cleaned = normalize_skill_name(name)
    if len(cleaned) < 2 or len(cleaned) > 80:
        raise JobDomainError("Skill name must be between 2 and 80 characters.")

    skill = Skill.objects.select_for_update(no_key=True).get(pk=skill_id)
    if find_skill_by_canonical_name(cleaned, exclude_pk=skill.pk) is not None:
        raise JobDomainError("A skill with this name already exists.")

    skill.name = cleaned
    skill.is_candidate_selectable = bool(is_candidate_selectable)
    try:
        with transaction.atomic():
            skill.save(update_fields=["name", "is_candidate_selectable", "updated_at"])
    except IntegrityError as exc:
        raise JobDomainError("A skill with this name already exists.") from exc
    return skill


@transaction.atomic
def set_skills_candidate_selectability(*, skill_ids: list[UUID], selectable: bool) -> int:
    """Atomically update candidate selectability with deterministic ascending-PK row locking."""
    ordered_ids = sorted(set(skill_ids))
    if not ordered_ids:
        return 0
    locked_ids = list(
        Skill.objects.select_for_update(no_key=True)
        .filter(pk__in=ordered_ids)
        .order_by("id")
        .values_list("id", flat=True)
    )
    if not locked_ids:
        return 0
    return Skill.objects.filter(pk__in=locked_ids).update(
        is_candidate_selectable=bool(selectable),
        updated_at=timezone.now(),
    )


def _assert_superadmin_moderator(reviewer: User) -> None:
    if not (
        reviewer
        and reviewer.is_active
        and getattr(reviewer, "is_account_usable", False)
        and reviewer.is_staff
        and reviewer.is_superuser
        and reviewer.role == UserRole.SUPERADMIN
    ):
        raise JobDomainError("Active superadmin privileges are required to moderate skills.")


def _acquire_skill_advisory_locks(normalized_keys: set[str]) -> None:
    """Acquire transaction-scoped PostgreSQL advisory locks in strict ascending bigint order."""
    keys = sorted({k for k in normalized_keys if k})
    if not keys:
        return
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT pg_advisory_xact_lock(lock_key)
            FROM (
                SELECT DISTINCT hashtextextended('gantav_skill:' || k, 0) AS lock_key
                FROM unnest(%s::text[]) AS k
                ORDER BY 1
            ) ordered_locks
            """,
            [keys],
        )


def approve_skill_suggestion(
    suggestion_id: UUID,
    *,
    reviewer: User,
    canonical_name: str | None = None,
) -> tuple[Skill, int]:
    """Atomically approve a pending SkillSuggestion and any matching pending duplicates.

    Creates or promotes the canonical Skill via resolve_or_create_canonical_skill()
    and never creates CandidateSkill associations automatically.
    """
    _assert_superadmin_moderator(reviewer)

    peek = (
        SkillSuggestion.objects.filter(pk=suggestion_id)
        .values("proposed_name", "normalized_name")
        .first()
    )
    if peek is None:
        raise JobDomainError("Skill suggestion not found.")

    peeked_norm = str(peek["normalized_name"])
    target_name = normalize_skill_name(canonical_name if canonical_name is not None else str(peek["proposed_name"]))
    if len(target_name) < 2 or len(target_name) > 80:
        raise JobDomainError("Skill name must be between 2 and 80 characters.")
    target_norm = target_name.lower()

    with transaction.atomic():
        _acquire_skill_advisory_locks({peeked_norm, target_norm})

        target = SkillSuggestion.objects.select_for_update().get(pk=suggestion_id)
        if target.status != SkillSuggestionStatus.PENDING:
            raise JobTransitionError(
                f"Skill suggestion cannot be approved from '{target.status}' status."
            )
        if target.normalized_name != peeked_norm:
            raise JobDomainError("Skill suggestion normalized name changed concurrently.")

        skill, _ = resolve_or_create_canonical_skill(
            target_name,
            create_origin=SkillOrigin.SUGGESTION_APPROVED,
            create_selectable=True,
            promote_selectable=True,
        )

        matching_ids = list(
            SkillSuggestion.objects.select_for_update()
            .filter(
                normalized_name__in={peeked_norm, target_norm},
                status=SkillSuggestionStatus.PENDING,
            )
            .order_by("id")
            .values_list("id", flat=True)
        )
        now = timezone.now()
        approved_count = SkillSuggestion.objects.filter(pk__in=matching_ids).update(
            status=SkillSuggestionStatus.APPROVED,
            reviewed_by=reviewer,
            reviewed_at=now,
            approved_skill=skill,
            rejection_reason="",
            updated_at=now,
        )
        return skill, approved_count


@transaction.atomic
def reject_skill_suggestion(
    suggestion_id: UUID,
    *,
    reviewer: User,
    reason: str,
) -> SkillSuggestion:
    """Reject a single pending SkillSuggestion without deleting or modifying any canonical Skill."""
    _assert_superadmin_moderator(reviewer)
    cleaned_reason = (reason or "").strip()
    if len(cleaned_reason) < 3 or len(cleaned_reason) > 300:
        raise JobDomainError("Rejection reason must be between 3 and 300 characters.")

    suggestion = SkillSuggestion.objects.select_for_update().filter(pk=suggestion_id).first()
    if suggestion is None:
        raise JobDomainError("Skill suggestion not found.")
    if suggestion.status != SkillSuggestionStatus.PENDING:
        raise JobTransitionError(
            f"Skill suggestion cannot be rejected from '{suggestion.status}' status."
        )

    now = timezone.now()
    suggestion.status = SkillSuggestionStatus.REJECTED
    suggestion.reviewed_by = reviewer
    suggestion.reviewed_at = now
    suggestion.rejection_reason = cleaned_reason
    suggestion.save(
        update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason", "updated_at"]
    )
    return suggestion


def _resolve_or_create_skills(skill_names: list[str] | None) -> list[Skill]:
    if skill_names is None:
        return []
    deduped: dict[str, str] = {}
    for raw in skill_names:
        cleaned = normalize_skill_name(raw)
        if not cleaned or len(cleaned) > 80:
            continue
        key = cleaned.lower()
        if key not in deduped:
            deduped[key] = cleaned

    resolved: list[Skill] = []
    for key in sorted(deduped.keys()):
        skill, _ = resolve_or_create_canonical_skill(
            deduped[key],
            create_origin=SkillOrigin.EMPLOYER_AUTO,
            create_selectable=False,
            promote_selectable=False,
        )
        resolved.append(skill)
    return resolved


def refresh_job_search_vector(job: JobPosting) -> None:
    """Update PostgreSQL SearchVectorField using weighted job fields and M2M skills."""
    skill_text = " ".join(job.skills.values_list("name", flat=True))
    category_name = job.category.name if job.category_id else ""
    district_name = job.district.name if job.district_id else ""
    province_name = job.province.name if job.province_id else ""
    org_name = job.organization.name if job.organization_id else ""

    vector = (
        SearchVector("title", weight="A", config="english")
        + SearchVector(Value(skill_text), weight="A", config="english")
        + SearchVector(Value(category_name), weight="B", config="english")
        + SearchVector("industry", weight="B", config="english")
        + SearchVector(Value(org_name), weight="B", config="english")
        + SearchVector(Value(f"{district_name} {province_name}"), weight="B", config="english")
        + SearchVector("summary", weight="C", config="english")
        + SearchVector("description", weight="C", config="english")
        + SearchVector("locality", weight="C", config="english")
    )
    JobPosting.objects.filter(pk=job.pk).update(search_vector=vector)


def refresh_organization_jobs_search_vectors(organization: EmployerOrganization) -> int:
    """Refresh PostgreSQL search vectors for all jobs belonging to an organization after rename."""
    jobs = (
        JobPosting.objects.select_related("organization", "category", "province", "district")
        .prefetch_related("skills")
        .filter(organization_id=organization.pk)
    )
    refreshed = 0
    for job in jobs:
        refresh_job_search_vector(job)
        refreshed += 1
    return refreshed


def _record_status_history(
    *,
    job: JobPosting,
    from_status: str,
    to_status: str,
    actor: User | None,
    reason: str = "",
) -> JobStatusHistory:
    return JobStatusHistory.objects.create(
        job=job,
        actor=actor,
        from_status=from_status,
        to_status=to_status,
        reason=reason.strip()[:1000],
    )


def _validate_ready_for_publication(job: JobPosting) -> None:
    if not job.title.strip() or len(job.title.strip()) < 3:
        raise JobDomainError("Job title must be at least 3 characters before publishing.")
    if not job.description.strip() or len(job.description.strip()) < 30:
        raise JobDomainError("Job description must be at least 30 characters before publishing.")
    if job.workplace_type != WorkplaceType.REMOTE and job.district_id is None:
        raise JobDomainError("Non-remote jobs must specify at least a District.")
    if job.salary_min is not None and job.salary_max is not None and job.salary_max < job.salary_min:
        raise JobDomainError("Maximum salary cannot be less than minimum salary.")
    if job.application_deadline is not None and job.application_deadline <= timezone.now():
        raise JobDomainError("Application deadline must be in the future.")


@transaction.atomic
def create_job_draft(
    *,
    organization: EmployerOrganization,
    actor: User,
    data: dict[str, object],
    skill_names: list[str] | None = None,
) -> JobPosting:
    """Create a new job in DRAFT status and record initial status history."""
    locked_org = EmployerOrganization.objects.select_for_update().get(pk=organization.pk)
    if locked_org.verification_status == OrganizationVerificationStatus.SUSPENDED:
        raise JobTransitionError("Suspended organizations cannot create jobs.")

    province, district, municipality = validate_location_hierarchy(
        province=data.get("province"),  # type: ignore[arg-type]
        district=data.get("district"),  # type: ignore[arg-type]
        municipality=data.get("municipality"),  # type: ignore[arg-type]
    )
    data = {**data, "province": province, "district": district, "municipality": municipality}

    title = str(data["title"]).strip()
    job = JobPosting.objects.create(
        organization=locked_org,
        created_by=actor,
        updated_by=actor,
        slug=generate_unique_job_slug(title),
        status=JobStatus.DRAFT,
        **data,
    )
    if skill_names:
        job.skills.set(_resolve_or_create_skills(skill_names))

    refresh_job_search_vector(job)
    _record_status_history(job=job, from_status="", to_status=JobStatus.DRAFT, actor=actor)
    return job


@transaction.atomic
def update_job_posting(
    *,
    job: JobPosting,
    actor: User,
    data: dict[str, object],
    skill_names: list[str] | None = None,
) -> JobPosting:
    """Update editable fields of a job posting and refresh PostgreSQL search vector."""
    # Canonical lock order: EmployerOrganization -> JobPosting
    locked_org = EmployerOrganization.objects.select_for_update().get(pk=job.organization_id)
    locked = (
        JobPosting.objects.select_for_update(of=("self",))
        .select_related("organization", "category", "province", "district", "municipality")
        .get(pk=job.pk)
    )
    locked.organization = locked_org

    if locked_org.verification_status in (
        OrganizationVerificationStatus.REJECTED,
        OrganizationVerificationStatus.SUSPENDED,
    ):
        raise JobTransitionError("Rejected or suspended organizations cannot edit jobs.")

    if locked.status not in EDITABLE_JOB_STATUSES:
        raise JobTransitionError(
            f"Jobs in '{locked.status}' status cannot be edited. Duplicate into a new draft instead."
        )

    province = data.get("province", locked.province)
    district = data.get("district", locked.district)
    municipality = data.get("municipality", locked.municipality)
    province, district, municipality = validate_location_hierarchy(
        province=province,  # type: ignore[arg-type]
        district=district,  # type: ignore[arg-type]
        municipality=municipality,  # type: ignore[arg-type]
    )
    data = {**data, "province": province, "district": district, "municipality": municipality}

    for field, value in data.items():
        setattr(locked, field, value)
    locked.updated_by = actor

    routed_to_review = False
    prev_status = locked.status
    if locked.status == JobStatus.PUBLISHED:
        _validate_ready_for_publication(locked)
        if locked.organization.verification_status != OrganizationVerificationStatus.VERIFIED:
            locked.status = JobStatus.PENDING_REVIEW
            routed_to_review = True

    locked.save()
    if skill_names is not None:
        locked.skills.set(_resolve_or_create_skills(skill_names))

    refresh_job_search_vector(locked)
    if routed_to_review:
        _record_status_history(
            job=locked,
            from_status=prev_status,
            to_status=JobStatus.PENDING_REVIEW,
            actor=actor,
            reason="Edited published job by unverified organization; routed to moderation review.",
        )
    return locked


@transaction.atomic
def submit_job_for_publication(
    *,
    job: JobPosting,
    actor: User,
    force_manual_review: bool = False,
) -> JobPosting:
    """Submit a DRAFT or REJECTED job according to organization verification policy."""
    # Canonical lock order: EmployerOrganization -> JobPosting
    locked_org = EmployerOrganization.objects.select_for_update().get(pk=job.organization_id)
    locked = (
        JobPosting.objects.select_for_update(of=("self",))
        .select_related("organization")
        .get(pk=job.pk)
    )
    locked.organization = locked_org
    if locked.status not in (JobStatus.DRAFT, JobStatus.REJECTED):
        raise JobTransitionError(f"Cannot submit a job from '{locked.status}' status.")

    _validate_ready_for_publication(locked)

    org_status = locked_org.verification_status
    if org_status in (
        OrganizationVerificationStatus.REJECTED,
        OrganizationVerificationStatus.SUSPENDED,
    ):
        raise JobTransitionError("Rejected or suspended organizations cannot publish or submit jobs.")

    now = timezone.now()
    prev_status = locked.status
    if org_status == OrganizationVerificationStatus.VERIFIED and not force_manual_review:
        locked.status = JobStatus.PUBLISHED
        locked.published_at = locked.published_at or now
        locked.expires_at = locked.application_deadline or (now + timedelta(days=DEFAULT_PUBLICATION_DAYS))
        locked.rejection_reason = ""
        reason = "Direct publication by verified organization."
    else:
        locked.status = JobStatus.PENDING_REVIEW
        locked.rejection_reason = ""
        reason = "Submitted for superadmin moderation review."

    locked.updated_by = actor
    locked.save(
        update_fields=[
            "status",
            "published_at",
            "expires_at",
            "rejection_reason",
            "updated_by",
            "updated_at",
        ]
    )
    refresh_job_search_vector(locked)
    _record_status_history(job=locked, from_status=prev_status, to_status=locked.status, actor=actor, reason=reason)
    return locked


@transaction.atomic
def approve_job_posting(*, job: JobPosting, admin_user: User, reason: str = "") -> JobPosting:
    """Superadmin approves a PENDING_REVIEW job of a VERIFIED organization into PUBLISHED status."""
    if not is_authorized_superadmin(admin_user):
        raise JobTransitionError("Only active superadmins can approve jobs.")

    # Canonical lock order: EmployerOrganization -> JobPosting
    locked_org = EmployerOrganization.objects.select_for_update().get(pk=job.organization_id)
    locked = (
        JobPosting.objects.select_for_update(of=("self",))
        .select_related("organization")
        .get(pk=job.pk)
    )
    locked.organization = locked_org
    if locked.status != JobStatus.PENDING_REVIEW:
        raise JobTransitionError(f"Only PENDING_REVIEW jobs can be approved (current: '{locked.status}').")
    if locked_org.verification_status != OrganizationVerificationStatus.VERIFIED:
        raise JobTransitionError(
            "Only jobs belonging to verified organizations can be approved for publication."
        )

    _validate_ready_for_publication(locked)
    now = timezone.now()
    prev_status = locked.status
    locked.status = JobStatus.PUBLISHED
    locked.published_at = locked.published_at or now
    locked.expires_at = locked.application_deadline or (now + timedelta(days=DEFAULT_PUBLICATION_DAYS))
    locked.rejection_reason = ""
    locked.updated_by = admin_user
    locked.save(
        update_fields=["status", "published_at", "expires_at", "rejection_reason", "updated_by", "updated_at"]
    )
    refresh_job_search_vector(locked)
    history = _record_status_history(
        job=locked,
        from_status=prev_status,
        to_status=JobStatus.PUBLISHED,
        actor=admin_user,
        reason=reason or "Approved by superadmin.",
    )
    from apps.notifications.outbox import enqueue_outbox_event

    enqueue_outbox_event(
        event_type=OutboxEventType.JOB_MODERATION_APPROVED,
        dedupe_key=f"job:{locked.id}:mod:{history.id}",
        job=locked,
        payload={"from_status": prev_status, "to_status": JobStatus.PUBLISHED},
    )
    return locked


@transaction.atomic
def reject_job_posting(*, job: JobPosting, admin_user: User, reason: str) -> JobPosting:
    """Superadmin rejects a PENDING_REVIEW job with a mandatory reason."""
    if not is_authorized_superadmin(admin_user):
        raise JobTransitionError("Only active superadmins can reject jobs.")
    cleaned_reason = (reason or "").strip()
    if len(cleaned_reason) < 5:
        raise JobDomainError("A rejection reason of at least 5 characters is required.")

    locked = JobPosting.objects.select_for_update().get(pk=job.pk)
    if locked.status != JobStatus.PENDING_REVIEW:
        raise JobTransitionError(f"Only PENDING_REVIEW jobs can be rejected (current: '{locked.status}').")

    prev_status = locked.status
    locked.status = JobStatus.REJECTED
    locked.rejection_reason = cleaned_reason[:1000]
    locked.updated_by = admin_user
    locked.save(update_fields=["status", "rejection_reason", "updated_by", "updated_at"])
    history = _record_status_history(
        job=locked,
        from_status=prev_status,
        to_status=JobStatus.REJECTED,
        actor=admin_user,
        reason=cleaned_reason,
    )
    from apps.notifications.outbox import enqueue_outbox_event

    enqueue_outbox_event(
        event_type=OutboxEventType.JOB_MODERATION_REJECTED,
        dedupe_key=f"job:{locked.id}:mod:{history.id}",
        job=locked,
        payload={
            "from_status": prev_status,
            "to_status": JobStatus.REJECTED,
            "reason": cleaned_reason[:1000],
        },
    )
    return locked


@transaction.atomic
def pause_job_posting(*, job: JobPosting, actor: User, reason: str = "") -> JobPosting:
    locked = JobPosting.objects.select_for_update().get(pk=job.pk)
    if locked.status != JobStatus.PUBLISHED:
        raise JobTransitionError("Only PUBLISHED jobs can be paused.")
    prev = locked.status
    locked.status = JobStatus.PAUSED
    locked.updated_by = actor
    locked.save(update_fields=["status", "updated_by", "updated_at"])
    _record_status_history(job=locked, from_status=prev, to_status=JobStatus.PAUSED, actor=actor, reason=reason)
    return locked


@transaction.atomic
def reopen_job_posting(*, job: JobPosting, actor: User, reason: str = "") -> JobPosting:
    # Canonical lock order: EmployerOrganization -> JobPosting
    locked_org = EmployerOrganization.objects.select_for_update().get(pk=job.organization_id)
    locked = (
        JobPosting.objects.select_for_update(of=("self",))
        .select_related("organization")
        .get(pk=job.pk)
    )
    locked.organization = locked_org
    if locked.status != JobStatus.PAUSED:
        raise JobTransitionError("Only PAUSED jobs can be reopened.")

    org_status = locked_org.verification_status
    if org_status in (
        OrganizationVerificationStatus.REJECTED,
        OrganizationVerificationStatus.SUSPENDED,
    ):
        raise JobTransitionError("Rejected or suspended organizations cannot reopen jobs.")

    _validate_ready_for_publication(locked)
    if locked.expires_at and locked.expires_at <= timezone.now():
        raise JobTransitionError("Cannot reopen an expired job. Update deadline or duplicate into a new draft.")

    prev = locked.status
    if org_status == OrganizationVerificationStatus.VERIFIED:
        locked.status = JobStatus.PUBLISHED
        history_reason = reason or "Reopened by verified organization."
    else:
        locked.status = JobStatus.PENDING_REVIEW
        history_reason = reason or "Reopened paused job by unverified organization; routed to moderation review."

    locked.updated_by = actor
    locked.save(update_fields=["status", "updated_by", "updated_at"])
    _record_status_history(job=locked, from_status=prev, to_status=locked.status, actor=actor, reason=history_reason)
    return locked


@transaction.atomic
def close_job_posting(*, job: JobPosting, actor: User, reason: str = "") -> JobPosting:
    locked = JobPosting.objects.select_for_update().get(pk=job.pk)
    if locked.status not in (JobStatus.PUBLISHED, JobStatus.PAUSED, JobStatus.PENDING_REVIEW):
        raise JobTransitionError(f"Cannot close a job in '{locked.status}' status.")
    prev = locked.status
    locked.status = JobStatus.CLOSED
    locked.closed_at = timezone.now()
    locked.updated_by = actor
    locked.save(update_fields=["status", "closed_at", "updated_by", "updated_at"])
    _record_status_history(job=locked, from_status=prev, to_status=JobStatus.CLOSED, actor=actor, reason=reason)
    return locked


@transaction.atomic
def archive_job_posting(*, job: JobPosting, actor: User, membership: EmployerMembership) -> JobPosting:
    if membership.role not in JOB_ARCHIVER_ROLES:
        raise JobTransitionError("Only organization owners or admins can archive jobs.")
    locked = JobPosting.objects.select_for_update().get(pk=job.pk)
    if locked.status not in (JobStatus.DRAFT, JobStatus.CLOSED, JobStatus.EXPIRED, JobStatus.REJECTED):
        raise JobTransitionError("Only DRAFT, CLOSED, EXPIRED, or REJECTED jobs can be archived.")
    prev = locked.status
    locked.status = JobStatus.ARCHIVED
    locked.updated_by = actor
    locked.save(update_fields=["status", "updated_by", "updated_at"])
    _record_status_history(job=locked, from_status=prev, to_status=JobStatus.ARCHIVED, actor=actor)
    return locked


@transaction.atomic
def duplicate_job_posting(*, job: JobPosting, actor: User) -> JobPosting:
    """Clone an existing organization job into a fresh DRAFT (resetting moderation & promotion flags)."""
    # Canonical lock order: EmployerOrganization -> JobPosting
    locked_org = EmployerOrganization.objects.select_for_update().get(pk=job.organization_id)
    locked_job = (
        JobPosting.objects.select_for_update(of=("self",))
        .prefetch_related("skills")
        .get(pk=job.pk)
    )
    if locked_org.verification_status in (
        OrganizationVerificationStatus.REJECTED,
        OrganizationVerificationStatus.SUSPENDED,
    ):
        raise JobTransitionError("Rejected or suspended organizations cannot duplicate jobs.")

    new_title = f"{locked_job.title[:170]} (Copy)"
    cloned = JobPosting.objects.create(
        organization=locked_org,
        created_by=actor,
        updated_by=actor,
        title=new_title,
        slug=generate_unique_job_slug(new_title),
        summary=locked_job.summary,
        description=locked_job.description,
        responsibilities=locked_job.responsibilities,
        requirements=locked_job.requirements,
        category=locked_job.category,
        industry=locked_job.industry,
        employment_type=locked_job.employment_type,
        workplace_type=locked_job.workplace_type,
        experience_level=locked_job.experience_level,
        education_level=locked_job.education_level,
        vacancies=locked_job.vacancies,
        salary_currency=locked_job.salary_currency,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_period=job.salary_period,
        salary_visibility=job.salary_visibility,
        province=job.province,
        district=job.district,
        municipality=job.municipality,
        locality=job.locality,
        status=JobStatus.DRAFT,
        seo_title=job.seo_title,
        seo_description=job.seo_description,
    )
    cloned.skills.set(job.skills.all())
    refresh_job_search_vector(cloned)
    _record_status_history(
        job=cloned,
        from_status="",
        to_status=JobStatus.DRAFT,
        actor=actor,
        reason=f"Duplicated from job {job.id}.",
    )
    return cloned


def record_unique_job_view(*, job: JobPosting, viewer_fingerprint: str) -> bool:
    """Increment views_count at most once per viewer fingerprint per 30 minutes via Redis cache."""
    digest = hashlib.sha256(f"{job.pk}:{viewer_fingerprint}".encode("utf-8")).hexdigest()[:32]
    cache_key = f"job_view:{digest}"
    added = cache.add(cache_key, 1, timeout=VIEW_DEDUPE_TTL_SECONDS)
    if added:
        JobPosting.objects.filter(pk=job.pk).update(views_count=F("views_count") + 1)
        return True
    return False


def expire_overdue_jobs(batch_size: int = 200) -> int:
    """Idempotently expire PUBLISHED/PAUSED jobs past deadline or expires_at with row locking."""
    now = timezone.now()
    expired_count = 0

    with transaction.atomic():
        overdue_jobs = list(
            JobPosting.objects.select_for_update(skip_locked=True)
            .filter(status__in=[JobStatus.PUBLISHED, JobStatus.PAUSED])
            .filter(
                Q(application_deadline__isnull=False, application_deadline__lte=now)
                | Q(expires_at__isnull=False, expires_at__lte=now)
            )[:batch_size]
        )
        for job in overdue_jobs:
            prev = job.status
            job.status = JobStatus.EXPIRED
            job.save(update_fields=["status", "updated_at"])
            _record_status_history(
                job=job,
                from_status=prev,
                to_status=JobStatus.EXPIRED,
                actor=None,
                reason="Automatically expired past deadline/expiry date.",
            )
            expired_count += 1

    if expired_count:
        logger.info("Expired %d overdue job postings.", expired_count)
    return expired_count
