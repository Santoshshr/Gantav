from django.contrib import admin

from .models import (
    CandidateEducation,
    CandidateExperience,
    CandidateSkill,
    JobSeekerProfile,
)


@admin.register(JobSeekerProfile)
class JobSeekerProfileAdmin(admin.ModelAdmin):
    # Private phone_number and expected_salary_* are intentionally excluded from list_display/list_filter/search_fields.
    list_display = (
        "full_name",
        "user",
        "experience_level",
        "employment_preference",
        "profile_completion",
        "updated_at",
    )
    list_filter = ("experience_level", "employment_preference")
    search_fields = ("full_name", "user__email", "headline", "current_location")
    readonly_fields = (
        "id",
        "is_phone_verified",
        "expected_salary_currency",
        "profile_completion",
        "created_at",
        "updated_at",
    )


@admin.register(CandidateSkill)
class CandidateSkillAdmin(admin.ModelAdmin):
    list_display = ("profile", "skill", "proficiency", "years_experience", "created_at")
    list_filter = ("proficiency",)
    search_fields = ("profile__full_name", "skill__name")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(CandidateEducation)
class CandidateEducationAdmin(admin.ModelAdmin):
    list_display = ("profile", "institution", "degree_title", "start_date", "end_date", "is_current")
    list_filter = ("education_level", "is_current")
    search_fields = ("profile__full_name", "institution", "degree_title")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(CandidateExperience)
class CandidateExperienceAdmin(admin.ModelAdmin):
    list_display = ("profile", "company_name", "job_title", "employment_type", "start_date", "end_date", "is_current")
    list_filter = ("employment_type", "is_current")
    search_fields = ("profile__full_name", "company_name", "job_title")
    readonly_fields = ("id", "created_at", "updated_at")
