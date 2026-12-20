"""PostgreSQL full-text search and parameterized filtering for public job discovery."""
from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from django.contrib.postgres.search import SearchQuery, SearchRank
from django.db.models import Case, F, IntegerField, Q, QuerySet, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.employers.models import OrganizationVerificationStatus
from apps.jobs.models import (
    EmploymentType,
    JobExperienceLevel,
    JobPosting,
    JobStatus,
    SalaryVisibility,
    WorkplaceType,
)

MAX_SEARCH_QUERY_LENGTH = 200
MAX_POSITIVE_INT = 2_147_483_647  # PostgreSQL 32-bit signed IntegerField / PositiveIntegerField max


def _is_valid_uuid(value: str) -> bool:
    try:
        UUID(value)
        return True
    except ValueError:
        return False


def _parse_positive_int(raw: str | None) -> int | None:
    if not raw:
        return None
    try:
        val = int(raw.strip())
        return val if 0 <= val <= MAX_POSITIVE_INT else None
    except ValueError:
        return None


def get_public_jobs_queryset() -> QuerySet[JobPosting]:
    """Return strictly PUBLISHED, non-expired jobs belonging to VERIFIED organizations."""
    now = timezone.now()
    return (
        JobPosting.objects.select_related(
            "organization",
            "category",
            "province",
            "district",
            "municipality",
        )
        .prefetch_related("skills")
        .filter(
            status=JobStatus.PUBLISHED,
            organization__verification_status=OrganizationVerificationStatus.VERIFIED,
        )
        .filter(Q(application_deadline__isnull=True) | Q(application_deadline__gt=now))
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
    )


def search_public_jobs(params: dict[str, str]) -> QuerySet[JobPosting]:
    """Apply safe parameterized PostgreSQL FTS, structured filters, and allowlisted sorting."""
    qs = get_public_jobs_queryset()

    # 1. Full-text search (bounded length, parameterized websearch query)
    raw_q = (params.get("q") or "").strip()[:MAX_SEARCH_QUERY_LENGTH]
    has_query = False
    if raw_q:
        has_query = True
        search_query = SearchQuery(raw_q, config="english", search_type="websearch")
        qs = qs.annotate(rank=SearchRank(F("search_vector"), search_query)).filter(
            search_vector=search_query
        )

    # 2. Category (slug or UUID)
    category = (params.get("category") or "").strip()
    if category:
        if _is_valid_uuid(category):
            qs = qs.filter(category_id=category)
        else:
            qs = qs.filter(category__slug=category)

    # 3. Industry (case-insensitive substring)
    industry = (params.get("industry") or "").strip()[:120]
    if industry:
        qs = qs.filter(industry__icontains=industry)

    # 4. Skills (comma-separated slugs or names)
    raw_skills = (params.get("skill") or params.get("skills") or "").strip()
    if raw_skills:
        skill_terms = [s.strip() for s in raw_skills.split(",") if s.strip()][:10]
        if skill_terms:
            skill_q = Q()
            for term in skill_terms:
                skill_q |= Q(skills__slug__iexact=term) | Q(skills__name__iexact=term)
            qs = qs.filter(skill_q).distinct()

    # 5. Nepal location hierarchy (province, district, municipality by UUID or slug)
    province = (params.get("province") or "").strip()
    if province:
        qs = qs.filter(province_id=province) if _is_valid_uuid(province) else qs.filter(province__slug=province)

    district = (params.get("district") or "").strip()
    if district:
        qs = qs.filter(district_id=district) if _is_valid_uuid(district) else qs.filter(district__slug=district)

    municipality = (params.get("municipality") or "").strip()
    if municipality:
        qs = (
            qs.filter(municipality_id=municipality)
            if _is_valid_uuid(municipality)
            else qs.filter(municipality__slug=municipality)
        )

    # 6. Enums (validated against TextChoices)
    employment_type = (params.get("employment_type") or "").strip().upper()
    if employment_type in EmploymentType.values:
        qs = qs.filter(employment_type=employment_type)

    workplace_type = (params.get("workplace_type") or "").strip().upper()
    if workplace_type in WorkplaceType.values:
        qs = qs.filter(workplace_type=workplace_type)

    experience_level = (params.get("experience_level") or "").strip().upper()
    if experience_level in JobExperienceLevel.values:
        qs = qs.filter(experience_level=experience_level)

    # 7. Salary range (NPR/USD integer) — strictly restricted to SHOW_RANGE jobs
    # so HIDDEN and NEGOTIABLE salaries can never be inferred via threshold probing.
    salary_min = _parse_positive_int(params.get("salary_min"))
    salary_max = _parse_positive_int(params.get("salary_max"))
    if salary_min is not None or salary_max is not None:
        qs = qs.filter(salary_visibility=SalaryVisibility.SHOW_RANGE)
        if salary_min is not None:
            qs = qs.filter(Q(salary_max__gte=salary_min) | Q(salary_min__gte=salary_min))
        if salary_max is not None:
            qs = qs.filter(Q(salary_min__lte=salary_max) | Q(salary_max__lte=salary_max))

    # 8. Posting date window (days)
    posted_within = _parse_positive_int(params.get("posted_within"))
    if posted_within is not None and 1 <= posted_within <= 365:
        cutoff = timezone.now() - timedelta(days=posted_within)
        qs = qs.filter(published_at__gte=cutoff)

    # 9. Featured filter
    featured = (params.get("featured") or "").strip().lower()
    if featured in ("true", "1", "yes"):
        now = timezone.now()
        qs = qs.filter(is_featured=True).filter(Q(featured_until__isnull=True) | Q(featured_until__gt=now))

    # 10. Safe allowlisted sorting
    ordering = (params.get("ordering") or "").strip().lower()
    if ordering == "relevance" and has_query:
        qs = qs.order_by("-rank", "-is_featured", "-published_at")
    elif ordering == "featured":
        qs = qs.order_by("-is_featured", "-is_urgent", "-published_at")
    elif ordering == "salary_desc":
        qs = qs.annotate(
            public_salary_sort=Case(
                When(
                    salary_visibility=SalaryVisibility.SHOW_RANGE,
                    then=Coalesce("salary_max", "salary_min"),
                ),
                default=Value(None),
                output_field=IntegerField(),
            ),
        ).order_by(F("public_salary_sort").desc(nulls_last=True), "-published_at", "-created_at", "id")
    elif ordering == "salary_asc":
        qs = qs.annotate(
            public_salary_sort=Case(
                When(
                    salary_visibility=SalaryVisibility.SHOW_RANGE,
                    then=Coalesce("salary_min", "salary_max"),
                ),
                default=Value(None),
                output_field=IntegerField(),
            ),
        ).order_by(F("public_salary_sort").asc(nulls_last=True), "-published_at", "-created_at", "id")
    elif ordering == "deadline":
        qs = qs.order_by(F("application_deadline").asc(nulls_last=True), "-published_at")
    else:
        if has_query:
            qs = qs.order_by("-rank", "-is_featured", "-published_at")
        else:
            qs = qs.order_by("-is_featured", "-published_at", "-created_at")

    return qs

