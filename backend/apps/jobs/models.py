"""Job marketplace models, constraints, indexes, and immutable status history."""
import secrets

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower
from django.utils.text import slugify

from apps.core.models import TimeStampedUUIDModel


class EmploymentType(models.TextChoices):
    FULL_TIME = "FULL_TIME", "Full-time"
    PART_TIME = "PART_TIME", "Part-time"
    CONTRACT = "CONTRACT", "Contract"
    INTERNSHIP = "INTERNSHIP", "Internship"
    FREELANCE = "FREELANCE", "Freelance"


class WorkplaceType(models.TextChoices):
    ONSITE = "ONSITE", "On-site"
    HYBRID = "HYBRID", "Hybrid"
    REMOTE = "REMOTE", "Remote"


class JobExperienceLevel(models.TextChoices):
    ENTRY = "ENTRY", "Entry Level"
    JUNIOR = "JUNIOR", "Junior (1–2 years)"
    MID = "MID", "Mid-Level (3–5 years)"
    SENIOR = "SENIOR", "Senior (5+ years)"
    LEAD = "LEAD", "Lead / Principal"
    EXECUTIVE = "EXECUTIVE", "Executive"


class EducationLevel(models.TextChoices):
    NONE = "NONE", "No Formal Requirement"
    SEE = "SEE", "SEE / SLC"
    PLUS_TWO = "PLUS_TWO", "+2 / Intermediate"
    BACHELORS = "BACHELORS", "Bachelor's Degree"
    MASTERS = "MASTERS", "Master's Degree"
    PHD = "PHD", "PhD / Doctorate"


class SalaryPeriod(models.TextChoices):
    MONTHLY = "MONTHLY", "Monthly"
    YEARLY = "YEARLY", "Yearly"
    HOURLY = "HOURLY", "Hourly"
    PROJECT = "PROJECT", "Per Project"


class SalaryVisibility(models.TextChoices):
    SHOW_RANGE = "SHOW_RANGE", "Show Salary Range"
    NEGOTIABLE = "NEGOTIABLE", "Negotiable"
    HIDDEN = "HIDDEN", "Hidden"


class JobStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    PENDING_REVIEW = "PENDING_REVIEW", "Pending Review"
    PUBLISHED = "PUBLISHED", "Published"
    PAUSED = "PAUSED", "Paused"
    REJECTED = "REJECTED", "Rejected"
    CLOSED = "CLOSED", "Closed"
    EXPIRED = "EXPIRED", "Expired"
    ARCHIVED = "ARCHIVED", "Archived"


def generate_unique_job_slug(title: str) -> str:
    base = slugify(title)[:190] or "job"
    for _ in range(10):
        candidate = f"{base}-{secrets.token_hex(3)}"
        if not JobPosting.objects.filter(slug=candidate).exists():
            return candidate
    return f"{base}-{secrets.token_hex(6)}"


class JobCategory(TimeStampedUUIDModel):
    """Normalized job category (e.g., Software Engineering, Finance, Healthcare)."""

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True)
    description = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "jobs_category"
        ordering = ["display_order", "name"]
        verbose_name_plural = "Job categories"

    def __str__(self) -> str:
        return self.name


class SkillOrigin(models.TextChoices):
    LEGACY_UNREVIEWED = "LEGACY_UNREVIEWED", "Legacy / Unreviewed"
    EMPLOYER_AUTO = "EMPLOYER_AUTO", "Employer Auto-Created"
    ADMIN_CURATED = "ADMIN_CURATED", "Admin Curated"
    SUGGESTION_APPROVED = "SUGGESTION_APPROVED", "Suggestion Approved"


class SkillSuggestionStatus(models.TextChoices):
    PENDING = "PENDING", "Pending Review"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"


class Skill(TimeStampedUUIDModel):
    """Normalized skill tag with case-insensitive uniqueness and candidate selectability."""

    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=100, unique=True)
    is_candidate_selectable = models.BooleanField(default=False, db_default=False)
    origin = models.CharField(
        max_length=24,
        choices=SkillOrigin.choices,
        default=SkillOrigin.LEGACY_UNREVIEWED,
        db_default=SkillOrigin.LEGACY_UNREVIEWED,
    )

    class Meta:
        db_table = "jobs_skill"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="unique_skill_name_ci",
            ),
        ]
        indexes = [
            models.Index(
                Lower("name"),
                condition=Q(is_candidate_selectable=True),
                name="jobs_skill_cand_sel_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SkillSuggestion(TimeStampedUUIDModel):
    """Candidate-submitted missing skill suggestion awaiting superadmin moderation."""

    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="skill_suggestions",
    )
    proposed_name = models.CharField(max_length=80)
    normalized_name = models.CharField(max_length=80)
    status = models.CharField(
        max_length=20,
        choices=SkillSuggestionStatus.choices,
        default=SkillSuggestionStatus.PENDING,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_skill_suggestions",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=300, blank=True, default="")
    approved_skill = models.ForeignKey(
        Skill,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="origin_suggestions",
    )

    class Meta:
        db_table = "jobs_skill_suggestion"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["submitted_by", "normalized_name"],
                condition=Q(status=SkillSuggestionStatus.PENDING),
                name="unique_pending_skill_suggestion_per_user",
            ),
            models.CheckConstraint(
                condition=Q(normalized_name=Lower("normalized_name")),
                name="skill_suggestion_normalized_lowercase",
            ),
            models.CheckConstraint(
                condition=~Q(status=SkillSuggestionStatus.APPROVED) | Q(approved_skill__isnull=False),
                name="skill_suggestion_approved_requires_skill",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["normalized_name", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.proposed_name} [{self.status}]"


class JobPosting(TimeStampedUUIDModel):
    """Core employer-owned job posting with lifecycle, search vector, and DB constraints."""

    # Ownership
    organization = models.ForeignKey(
        "employers.EmployerOrganization",
        on_delete=models.PROTECT,
        related_name="jobs",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_jobs",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_jobs",
    )

    # Identity & structured plain-text content
    title = models.CharField(max_length=180)
    slug = models.SlugField(max_length=220, unique=True)
    summary = models.CharField(max_length=300, blank=True)
    description = models.TextField(max_length=10000)
    responsibilities = models.TextField(max_length=5000, blank=True)
    requirements = models.TextField(max_length=5000, blank=True)

    # Classification
    category = models.ForeignKey(
        JobCategory,
        on_delete=models.PROTECT,
        related_name="jobs",
    )
    industry = models.CharField(max_length=120, blank=True, db_index=True)
    skills = models.ManyToManyField(Skill, blank=True, related_name="jobs")
    employment_type = models.CharField(
        max_length=20,
        choices=EmploymentType.choices,
        default=EmploymentType.FULL_TIME,
        db_index=True,
    )
    workplace_type = models.CharField(
        max_length=20,
        choices=WorkplaceType.choices,
        default=WorkplaceType.ONSITE,
        db_index=True,
    )
    experience_level = models.CharField(
        max_length=20,
        choices=JobExperienceLevel.choices,
        default=JobExperienceLevel.MID,
        db_index=True,
    )
    education_level = models.CharField(
        max_length=20,
        choices=EducationLevel.choices,
        default=EducationLevel.NONE,
    )
    vacancies = models.PositiveSmallIntegerField(default=1)

    # Compensation (integer NPR, never float)
    salary_currency = models.CharField(max_length=3, default="NPR")
    salary_min = models.PositiveIntegerField(null=True, blank=True)
    salary_max = models.PositiveIntegerField(null=True, blank=True)
    salary_period = models.CharField(
        max_length=20,
        choices=SalaryPeriod.choices,
        default=SalaryPeriod.MONTHLY,
    )
    salary_visibility = models.CharField(
        max_length=20,
        choices=SalaryVisibility.choices,
        default=SalaryVisibility.SHOW_RANGE,
    )

    # Nepal location hierarchy + optional locality text
    province = models.ForeignKey(
        "locations.Province",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="jobs",
    )
    district = models.ForeignKey(
        "locations.District",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="jobs",
    )
    municipality = models.ForeignKey(
        "locations.Municipality",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="jobs",
    )
    locality = models.CharField(max_length=120, blank=True)

    # Lifecycle & moderation
    status = models.CharField(
        max_length=20,
        choices=JobStatus.choices,
        default=JobStatus.DRAFT,
        db_index=True,
    )
    application_deadline = models.DateTimeField(null=True, blank=True, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(max_length=1000, blank=True)

    # Promotion readiness (admin-only writable)
    is_featured = models.BooleanField(default=False, db_index=True)
    is_urgent = models.BooleanField(default=False)
    featured_until = models.DateTimeField(null=True, blank=True)

    # SEO, full-text search & view tracking
    seo_title = models.CharField(max_length=160, blank=True)
    seo_description = models.CharField(max_length=300, blank=True)
    search_vector = SearchVectorField(null=True, blank=True)
    views_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "jobs_posting"
        ordering = ["-published_at", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(salary_min__isnull=True)
                | Q(salary_max__isnull=True)
                | Q(salary_max__gte=F("salary_min")),
                name="job_salary_max_gte_min",
            ),
            models.CheckConstraint(
                condition=Q(vacancies__gte=1),
                name="job_vacancies_positive",
            ),
            models.CheckConstraint(
                condition=~Q(status=JobStatus.PUBLISHED)
                | Q(workplace_type=WorkplaceType.REMOTE)
                | Q(district__isnull=False),
                name="published_non_remote_requires_district",
            ),
        ]
        indexes = [
            GinIndex(fields=["search_vector"], name="job_search_vector_gin"),
            models.Index(fields=["status", "published_at"]),
            models.Index(fields=["organization", "status", "created_at"]),
            models.Index(fields=["category", "status"]),
            models.Index(fields=["district", "status"]),
            models.Index(fields=["workplace_type", "status"]),
            models.Index(fields=["is_featured", "status", "published_at"]),
        ]

    def clean(self) -> None:
        super().clean()
        if self.municipality_id and self.district_id and self.municipality.district_id != self.district_id:
            raise ValidationError({"municipality": "Selected municipality does not belong to the selected district."})
        if self.district_id and self.province_id and self.district.province_id != self.province_id:
            raise ValidationError({"district": "Selected district does not belong to the selected province."})
        if self.municipality_id and self.province_id and self.municipality.district.province_id != self.province_id:
            raise ValidationError({"municipality": "Selected municipality does not belong to the selected province."})

    def __str__(self) -> str:
        return f"{self.title} [{self.status}]"


class JobStatusHistory(TimeStampedUUIDModel):
    """Append-only audit log of every job status transition."""

    job = models.ForeignKey(
        JobPosting,
        on_delete=models.CASCADE,
        related_name="status_history",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="job_status_actions",
    )
    from_status = models.CharField(max_length=20, choices=JobStatus.choices, blank=True)
    to_status = models.CharField(max_length=20, choices=JobStatus.choices)
    reason = models.TextField(max_length=1000, blank=True)

    class Meta:
        db_table = "jobs_status_history"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["job", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.job_id}: {self.from_status or 'NEW'} -> {self.to_status}"

