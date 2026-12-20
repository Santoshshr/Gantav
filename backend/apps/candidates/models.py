"""Job seeker profile and structured career-history models."""
from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.models import TimeStampedUUIDModel
from apps.jobs.models import EducationLevel, EmploymentType, SalaryPeriod


class ExperienceLevel(models.TextChoices):
    ENTRY = "ENTRY", "Entry Level"
    JUNIOR = "JUNIOR", "Junior (1–2 years)"
    MID = "MID", "Mid-Level (3–5 years)"
    SENIOR = "SENIOR", "Senior (5+ years)"
    LEAD = "LEAD", "Lead / Principal"
    EXECUTIVE = "EXECUTIVE", "Executive"


class EmploymentPreference(models.TextChoices):
    ONSITE = "ONSITE", "On-site"
    HYBRID = "HYBRID", "Hybrid"
    REMOTE = "REMOTE", "Remote"
    ANY = "ANY", "Open to any"


ALLOWED_EMPLOYMENT_TYPES = (
    "FULL_TIME",
    "PART_TIME",
    "CONTRACT",
    "INTERNSHIP",
    "FREELANCE",
)


class SkillProficiency(models.TextChoices):
    BEGINNER = "BEGINNER", "Beginner"
    INTERMEDIATE = "INTERMEDIATE", "Intermediate"
    ADVANCED = "ADVANCED", "Advanced"
    EXPERT = "EXPERT", "Expert"


class JobSeekerProfile(TimeStampedUUIDModel):
    """Core career profile owned by a single JOB_SEEKER account."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="job_seeker_profile",
    )
    full_name = models.CharField(max_length=150)
    headline = models.CharField(max_length=160, blank=True)
    summary = models.TextField(max_length=2000, blank=True)
    current_location = models.CharField(max_length=120, blank=True)
    preferred_work_locations = models.JSONField(default=list, blank=True)
    experience_level = models.CharField(
        max_length=20,
        choices=ExperienceLevel.choices,
        blank=True,
    )
    employment_preference = models.CharField(
        max_length=20,
        choices=EmploymentPreference.choices,
        blank=True,
    )
    preferred_employment_types = models.JSONField(default=list, blank=True)
    # Owner-only private contact & compensation fields (never exposed to employers/public/AI)
    phone_number = models.CharField(max_length=20, blank=True, default="", db_default="")
    is_phone_verified = models.BooleanField(default=False, db_default=False)
    expected_salary_currency = models.CharField(max_length=3, default="NPR", db_default="NPR")
    expected_salary_amount = models.PositiveIntegerField(null=True, blank=True)
    expected_salary_period = models.CharField(
        max_length=20,
        choices=SalaryPeriod.choices,
        blank=True,
        default="",
        db_default="",
    )
    profile_completion = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "candidates_job_seeker_profile"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(is_phone_verified=False),
                name="candidate_phone_unverified_only",
            ),
            models.CheckConstraint(
                condition=(Q(expected_salary_amount__isnull=True) & Q(expected_salary_period=""))
                | (
                    Q(expected_salary_amount__isnull=False)
                    & Q(expected_salary_amount__gt=0)
                    & ~Q(expected_salary_period="")
                ),
                name="candidate_expected_salary_amount_period_paired",
            ),
            models.CheckConstraint(
                condition=Q(expected_salary_currency="NPR"),
                name="candidate_expected_salary_currency_npr",
            ),
        ]

    def calculate_completion(self) -> int:
        # Founder decision D1: preserve the original 8-field completion formula unchanged.
        checks = [
            bool(self.full_name.strip()),
            bool(self.headline.strip()),
            bool(self.summary.strip()),
            bool(self.current_location.strip()),
            bool(self.preferred_work_locations),
            bool(self.experience_level),
            bool(self.employment_preference),
            bool(self.preferred_employment_types),
        ]
        return int(round((sum(checks) / len(checks)) * 100))

    def save(self, *args: object, **kwargs: object) -> None:
        self.profile_completion = self.calculate_completion()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"JobSeekerProfile<{self.user_id}>"


class CandidateSkill(TimeStampedUUIDModel):
    """Association between a JobSeekerProfile and a candidate-selectable canonical jobs.Skill."""

    profile = models.ForeignKey(
        JobSeekerProfile,
        on_delete=models.CASCADE,
        related_name="candidate_skills",
    )
    skill = models.ForeignKey(
        "jobs.Skill",
        on_delete=models.PROTECT,
        related_name="candidate_skills",
    )
    proficiency = models.CharField(
        max_length=20,
        choices=SkillProficiency.choices,
        blank=True,
        default="",
    )
    years_experience = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        db_table = "candidates_skill"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "skill"],
                name="unique_candidate_profile_skill",
            ),
            models.CheckConstraint(
                condition=Q(years_experience__isnull=True) | Q(years_experience__lte=50),
                name="candidate_skill_years_cap",
            ),
        ]
        indexes = [
            models.Index(fields=["profile", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"CandidateSkill<{self.profile_id}:{self.skill_id}>"


class CandidateEducation(TimeStampedUUIDModel):
    """Structured education history entry owned by a JobSeekerProfile."""

    profile = models.ForeignKey(
        JobSeekerProfile,
        on_delete=models.CASCADE,
        related_name="educations",
    )
    institution = models.CharField(max_length=180)
    education_level = models.CharField(
        max_length=20,
        choices=EducationLevel.choices,
        blank=True,
        default="",
    )
    degree_title = models.CharField(max_length=160)
    field_of_study = models.CharField(max_length=160, blank=True, default="")
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    is_current = models.BooleanField(default=False)
    grade_or_score = models.CharField(max_length=40, blank=True, default="")
    description = models.TextField(max_length=1000, blank=True, default="")

    class Meta:
        db_table = "candidates_education"
        ordering = ["-is_current", "-end_date", "-start_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(is_current=True, end_date__isnull=True)
                | Q(is_current=False, end_date__isnull=False, end_date__gte=F("start_date")),
                name="candidate_education_dates_consistent",
            ),
        ]
        indexes = [
            models.Index(fields=["profile", "start_date"]),
        ]

    def __str__(self) -> str:
        return f"CandidateEducation<{self.profile_id}:{self.degree_title}>"


class CandidateExperience(TimeStampedUUIDModel):
    """Structured employment history entry owned by a JobSeekerProfile."""

    profile = models.ForeignKey(
        JobSeekerProfile,
        on_delete=models.CASCADE,
        related_name="experiences",
    )
    company_name = models.CharField(max_length=180)
    job_title = models.CharField(max_length=160)
    employment_type = models.CharField(
        max_length=20,
        choices=EmploymentType.choices,
        blank=True,
        default="",
    )
    location = models.CharField(max_length=120, blank=True, default="")
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    is_current = models.BooleanField(default=False)
    description = models.TextField(max_length=2000, blank=True, default="")

    class Meta:
        db_table = "candidates_experience"
        ordering = ["-is_current", "-end_date", "-start_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(is_current=True, end_date__isnull=True)
                | Q(is_current=False, end_date__isnull=False, end_date__gte=F("start_date")),
                name="candidate_experience_dates_consistent",
            ),
        ]
        indexes = [
            models.Index(fields=["profile", "start_date"]),
        ]

    def __str__(self) -> str:
        return f"CandidateExperience<{self.profile_id}:{self.job_title}>"

