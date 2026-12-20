from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse

from apps.core.admin import AppendOnlyReadOnlyAdminMixin, SuperAdminOnlyAdminMixin

from .models import (
    JobCategory,
    JobPosting,
    JobStatus,
    JobStatusHistory,
    Skill,
    SkillOrigin,
    SkillSuggestion,
    SkillSuggestionStatus,
)
from .services import (
    JobDomainError,
    approve_job_posting,
    approve_skill_suggestion,
    find_skill_by_canonical_name,
    normalize_skill_name,
    reject_job_posting,
    reject_skill_suggestion,
    resolve_or_create_canonical_skill,
    set_skills_candidate_selectability,
    update_canonical_skill,
)


class SkillAdminForm(forms.ModelForm):
    class Meta:
        model = Skill
        fields = ("name", "is_candidate_selectable")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and not self.is_bound:
            # Explicit admin curation policy: new admin-curated skills default to candidate-selectable
            self.initial.setdefault("is_candidate_selectable", True)

    def clean_name(self) -> str:
        cleaned = normalize_skill_name(self.cleaned_data.get("name", ""))
        if len(cleaned) < 2 or len(cleaned) > 80:
            raise forms.ValidationError("Skill name must be between 2 and 80 characters.")
        if any(ord(ch) < 32 or ch in "<>" for ch in cleaned):
            raise forms.ValidationError("Skill name contains disallowed characters.")
        return cleaned

    def clean(self):
        cleaned_data = super().clean()
        cleaned_name = cleaned_data.get("name")
        if cleaned_name:
            exclude_pk = self.instance.pk if self.instance and self.instance.pk else None
            if find_skill_by_canonical_name(cleaned_name, exclude_pk=exclude_pk) is not None:
                self.add_error("name", "A skill with this name already exists (case-insensitive).")
        return cleaned_data


@admin.register(JobCategory)
class JobCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "display_order")
    list_filter = ("is_active",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Skill)
class SkillAdmin(SuperAdminOnlyAdminMixin, admin.ModelAdmin):
    form = SkillAdminForm
    list_display = ("name", "slug", "origin", "is_candidate_selectable", "updated_at")
    list_filter = ("origin", "is_candidate_selectable")
    search_fields = ("name", "slug")
    readonly_fields = ("id", "slug", "origin", "created_at", "updated_at")
    actions = ("approve_skills_for_candidates", "revoke_skills_for_candidates")

    def get_fields(self, request, obj=None):
        if obj is None:
            return ("name", "is_candidate_selectable")
        return ("id", "name", "slug", "origin", "is_candidate_selectable", "created_at", "updated_at")

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            return super().changeform_view(
                request,
                object_id=object_id,
                form_url=form_url,
                extra_context=extra_context,
            )
        except JobDomainError as exc:
            messages.error(request, str(exc))
            return HttpResponseRedirect(request.get_full_path())

    def save_model(self, request, obj, form, change):
        if not change:
            skill, created = resolve_or_create_canonical_skill(
                obj.name,
                create_origin=SkillOrigin.ADMIN_CURATED,
                create_selectable=bool(obj.is_candidate_selectable),
                promote_selectable=bool(obj.is_candidate_selectable),
            )
            obj.pk = skill.pk
            obj.name = skill.name
            obj.slug = skill.slug
            obj.origin = skill.origin
            obj.is_candidate_selectable = skill.is_candidate_selectable
            obj.created_at = skill.created_at
            obj.updated_at = skill.updated_at
            if not created:
                messages.info(
                    request,
                    f"Existing canonical skill '{skill.name}' was reused (origin: {skill.origin}).",
                )
        else:
            updated = update_canonical_skill(
                skill_id=obj.pk,
                name=obj.name,
                is_candidate_selectable=bool(obj.is_candidate_selectable),
            )
            obj.name = updated.name
            obj.is_candidate_selectable = updated.is_candidate_selectable
            obj.updated_at = updated.updated_at

    @admin.action(description="Approve selected skills for candidate selection")
    def approve_skills_for_candidates(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Superadmin access is required.")
            return
        count = set_skills_candidate_selectability(
            skill_ids=list(queryset.values_list("pk", flat=True)),
            selectable=True,
        )
        messages.success(request, f"Approved {count} skill(s) for candidate selection.")

    @admin.action(description="Revoke selected skills from candidate selection")
    def revoke_skills_for_candidates(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Superadmin access is required.")
            return
        count = set_skills_candidate_selectability(
            skill_ids=list(queryset.values_list("pk", flat=True)),
            selectable=False,
        )
        messages.success(request, f"Revoked candidate selection for {count} skill(s).")


@admin.register(SkillSuggestion)
class SkillSuggestionAdmin(SuperAdminOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("proposed_name", "status", "submitted_by", "approved_skill", "reviewed_by", "created_at")
    list_filter = ("status",)
    search_fields = ("proposed_name", "normalized_name", "submitted_by__email")
    readonly_fields = (
        "id",
        "submitted_by",
        "proposed_name",
        "normalized_name",
        "status",
        "reviewed_by",
        "reviewed_at",
        "rejection_reason",
        "approved_skill",
        "created_at",
        "updated_at",
    )
    actions = ("approve_selected_suggestions", "reject_selected_suggestions")

    def has_add_permission(self, request):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    @admin.action(description="Approve selected pending skill suggestions")
    def approve_selected_suggestions(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Superadmin access is required.")
            return
        approved_total = 0
        skipped = 0
        for suggestion_id in queryset.filter(status=SkillSuggestionStatus.PENDING).values_list("pk", flat=True):
            try:
                _, count = approve_skill_suggestion(suggestion_id, reviewer=request.user)
                approved_total += count
            except JobDomainError:
                skipped += 1
        messages.success(
            request,
            f"Approved {approved_total} suggestion(s)." + (f" Skipped {skipped}." if skipped else ""),
        )

    @admin.action(description="Reject selected pending skill suggestions")
    def reject_selected_suggestions(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Superadmin access is required.")
            return
        rejected_total = 0
        skipped = 0
        for suggestion_id in queryset.filter(status=SkillSuggestionStatus.PENDING).values_list("pk", flat=True):
            try:
                reject_skill_suggestion(
                    suggestion_id,
                    reviewer=request.user,
                    reason="Rejected during skill taxonomy moderation.",
                )
                rejected_total += 1
            except JobDomainError:
                skipped += 1
        messages.success(
            request,
            f"Rejected {rejected_total} suggestion(s)." + (f" Skipped {skipped}." if skipped else ""),
        )


@admin.register(JobPosting)
class JobPostingAdmin(SuperAdminOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "title",
        "organization",
        "category",
        "status",
        "workplace_type",
        "is_featured",
        "published_at",
        "application_deadline",
    )
    list_filter = ("status", "workplace_type", "employment_type", "is_featured", "is_urgent", "category")
    search_fields = ("title", "slug", "organization__name")
    readonly_fields = (
        "id",
        "slug",
        "status",
        "rejection_reason",
        "published_at",
        "closed_at",
        "search_vector",
        "views_count",
        "created_at",
        "updated_at",
    )
    actions = ("approve_selected_jobs", "reject_selected_jobs")

    @admin.action(description="Approve selected PENDING_REVIEW jobs")
    def approve_selected_jobs(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Active superadmin privileges are required.")
            return
        approved = 0
        skipped = 0
        for job in queryset.filter(status=JobStatus.PENDING_REVIEW).select_related("organization"):
            try:
                approve_job_posting(job=job, admin_user=request.user)
                approved += 1
            except JobDomainError:
                skipped += 1
        messages.success(
            request,
            f"Approved {approved} job(s)." + (f" Skipped {skipped}." if skipped else ""),
        )

    @admin.action(description="Reject selected PENDING_REVIEW jobs (reason required)")
    def reject_selected_jobs(self, request, queryset):
        if not self._is_authorized_superadmin(request):
            messages.error(request, "Active superadmin privileges are required.")
            return None
        error_message = ""
        reason = request.POST.get("reason", "")
        if "apply" in request.POST:
            cleaned = " ".join(reason.strip().split())
            if len(cleaned) < 5:
                error_message = "A rejection reason of at least 5 characters is required."
            else:
                rejected = 0
                skipped = 0
                for job in queryset.filter(status=JobStatus.PENDING_REVIEW):
                    try:
                        reject_job_posting(job=job, admin_user=request.user, reason=cleaned)
                        rejected += 1
                    except JobDomainError:
                        skipped += 1
                messages.success(
                    request,
                    f"Rejected {rejected} job(s)." + (f" Skipped {skipped}." if skipped else ""),
                )
                return None

        context = {
            **self.admin_site.each_context(request),
            "title": "Reject selected jobs",
            "description": "Provide a clear moderation reason for rejecting the selected pending jobs.",
            "submit_label": "Confirm Job Rejection",
            "action_name": "reject_selected_jobs",
            "action_checkbox_name": ACTION_CHECKBOX_NAME,
            "queryset": queryset,
            "reason": reason,
            "error_message": error_message,
            "cancel_url": reverse("admin:jobs_jobposting_changelist"),
        }
        return render(request, "admin/moderation_reason_action.html", context)


@admin.register(JobStatusHistory)
class JobStatusHistoryAdmin(AppendOnlyReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("job", "from_status", "to_status", "actor", "created_at")
    list_filter = ("to_status",)
    search_fields = ("job__title", "actor__email")
    readonly_fields = ("id", "job", "actor", "from_status", "to_status", "reason", "created_at", "updated_at")

