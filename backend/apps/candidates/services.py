"""Transactional candidate profile, phone normalization, and locked child-record services."""
from __future__ import annotations

import re
from datetime import date
from uuid import UUID

from django.db import IntegrityError, transaction

from apps.candidates.models import (
    CandidateEducation,
    CandidateExperience,
    CandidateSkill,
    JobSeekerProfile,
)
from apps.jobs.models import Skill, SkillSuggestion, SkillSuggestionStatus
from apps.jobs.serializers import SkillSerializer
from apps.jobs.services import find_skill_by_canonical_name, normalize_skill_name

MAX_CANDIDATE_SKILLS = 30
MAX_CANDIDATE_EDUCATION = 15
MAX_CANDIDATE_EXPERIENCE = 20
MAX_PENDING_SKILL_SUGGESTIONS = 10
MIN_HISTORY_DATE = date(1950, 1, 1)

# Format-only phone patterns (no carrier, allocation, reachability, or subscriber verification)
_PHONE_SEPARATORS_RE = re.compile(r"[\s\-().]+")
_NEPAL_LOCAL_MOBILE_RE = re.compile(r"^(96|97|98)\d{8}$")
_NEPAL_LOCAL_KTM_LANDLINE_RE = re.compile(r"^01\d{7}$")
_NEPAL_LOCAL_REGIONAL_LANDLINE_RE = re.compile(r"^0[2-9]\d{7}$")
_NEPAL_E164_RE = re.compile(r"^\+977((96|97|98)\d{8}|[1-9]\d{7})$")
_INTL_E164_RE = re.compile(r"^\+(?!977)[1-9]\d{6,14}$")


class CandidateDomainError(Exception):
    """Raised when a candidate profile validation or cap invariant fails."""


class CandidateConflictError(CandidateDomainError):
    """Raised on duplicate skill attachment or duplicate/existing skill suggestion."""

    def __init__(self, message: str, *, payload: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.payload = payload or {}


class CandidateNotFoundError(CandidateDomainError):
    """Raised when a requested candidate-owned record or selectable skill is not found."""


def normalize_and_validate_phone_number(raw: str | None) -> str:
    """Validate and normalize a contact phone number (format-only; never verified).

    - Empty / None clears the stored number to "".
    - Unambiguous Nepal local formats normalize to +977...
    - Valid international E.164 numbers are preserved as +<digits>.
    - Ambiguous or malformed inputs raise CandidateDomainError.
    """
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise CandidateDomainError("Phone number must be a string.")
    if any(ord(ch) < 32 for ch in raw):
        raise CandidateDomainError("Phone number contains invalid control characters.")
    stripped = raw.strip()
    if not stripped:
        return ""

    compact = _PHONE_SEPARATORS_RE.sub("", stripped)
    if _NEPAL_LOCAL_MOBILE_RE.match(compact):
        return f"+977{compact}"
    if _NEPAL_LOCAL_KTM_LANDLINE_RE.match(compact) or _NEPAL_LOCAL_REGIONAL_LANDLINE_RE.match(compact):
        return f"+977{compact[1:]}"
    if _NEPAL_E164_RE.match(compact) or _INTL_E164_RE.match(compact):
        return compact

    raise CandidateDomainError(
        "Enter a valid Nepal phone number (e.g., 98XXXXXXXX or 01XXXXXXX) or international E.164 format (+countrycode...)."
    )


def _lock_profile(profile: JobSeekerProfile) -> JobSeekerProfile:
    return JobSeekerProfile.objects.select_for_update().get(pk=profile.pk)


@transaction.atomic
def add_candidate_skill(
    profile: JobSeekerProfile,
    *,
    skill_id: UUID,
    proficiency: str = "",
    years_experience: int | None = None,
) -> CandidateSkill:
    locked_profile = _lock_profile(profile)

    skill = Skill.objects.filter(pk=skill_id, is_candidate_selectable=True).first()
    if skill is None:
        raise CandidateNotFoundError("Skill not found.")

    if CandidateSkill.objects.filter(profile=locked_profile, skill=skill).exists():
        raise CandidateConflictError("This skill is already added to your profile.")

    if CandidateSkill.objects.filter(profile=locked_profile).count() >= MAX_CANDIDATE_SKILLS:
        raise CandidateDomainError(f"You can attach up to {MAX_CANDIDATE_SKILLS} skills to your profile.")

    try:
        with transaction.atomic():
            item = CandidateSkill.objects.create(
                profile=locked_profile,
                skill=skill,
                proficiency=proficiency,
                years_experience=years_experience,
            )
    except IntegrityError as exc:
        raise CandidateConflictError("This skill is already added to your profile.") from exc

    return CandidateSkill.objects.select_related("skill").get(pk=item.pk)


@transaction.atomic
def update_candidate_skill(
    profile: JobSeekerProfile,
    *,
    item_id: UUID,
    updates: dict[str, object],
) -> CandidateSkill:
    item = (
        CandidateSkill.objects.select_for_update()
        .select_related("skill")
        .filter(pk=item_id, profile=profile)
        .first()
    )
    if item is None:
        raise CandidateNotFoundError("Candidate skill not found.")

    changed_fields: list[str] = []
    for field in ("proficiency", "years_experience"):
        if field in updates:
            setattr(item, field, updates[field])
            changed_fields.append(field)
    if changed_fields:
        changed_fields.append("updated_at")
        item.save(update_fields=changed_fields)
    return item


@transaction.atomic
def delete_candidate_skill(profile: JobSeekerProfile, *, item_id: UUID) -> None:
    deleted, _ = CandidateSkill.objects.filter(pk=item_id, profile=profile).delete()
    if deleted == 0:
        raise CandidateNotFoundError("Candidate skill not found.")


@transaction.atomic
def submit_skill_suggestion(profile: JobSeekerProfile, *, proposed_name: str) -> SkillSuggestion:
    cleaned = normalize_skill_name(proposed_name)
    if len(cleaned) < 2 or len(cleaned) > 80:
        raise CandidateDomainError("Proposed skill name must be between 2 and 80 characters.")
    if any(ord(ch) < 32 or ch in "<>" for ch in cleaned):
        raise CandidateDomainError("Proposed skill name contains disallowed characters.")

    # Only reveal existing skills that are already candidate-selectable.
    existing_skill = find_skill_by_canonical_name(cleaned)
    if existing_skill is not None and existing_skill.is_candidate_selectable:
        raise CandidateConflictError(
            "This skill already exists in the catalog.",
            payload={"existing_skill": SkillSerializer(existing_skill).data},
        )

    locked_profile = _lock_profile(profile)
    normalized = cleaned.lower()

    if SkillSuggestion.objects.filter(
        submitted_by=locked_profile.user,
        normalized_name=normalized,
        status=SkillSuggestionStatus.PENDING,
    ).exists():
        raise CandidateConflictError("You already have a pending suggestion for this skill.")

    pending_count = SkillSuggestion.objects.filter(
        submitted_by=locked_profile.user,
        status=SkillSuggestionStatus.PENDING,
    ).count()
    if pending_count >= MAX_PENDING_SKILL_SUGGESTIONS:
        raise CandidateDomainError(
            f"You can have at most {MAX_PENDING_SKILL_SUGGESTIONS} pending skill suggestions at a time."
        )

    try:
        with transaction.atomic():
            suggestion = SkillSuggestion.objects.create(
                submitted_by=locked_profile.user,
                proposed_name=cleaned,
                normalized_name=normalized,
                status=SkillSuggestionStatus.PENDING,
            )
    except IntegrityError as exc:
        raise CandidateConflictError("You already have a pending suggestion for this skill.") from exc

    return SkillSuggestion.objects.select_related("approved_skill").get(pk=suggestion.pk)


@transaction.atomic
def create_candidate_education(
    profile: JobSeekerProfile,
    *,
    validated_data: dict[str, object],
) -> CandidateEducation:
    locked_profile = _lock_profile(profile)
    if CandidateEducation.objects.filter(profile=locked_profile).count() >= MAX_CANDIDATE_EDUCATION:
        raise CandidateDomainError(
            f"You can add up to {MAX_CANDIDATE_EDUCATION} education records to your profile."
        )
    return CandidateEducation.objects.create(profile=locked_profile, **validated_data)


@transaction.atomic
def update_candidate_education(
    profile: JobSeekerProfile,
    *,
    item_id: UUID,
    validated_data: dict[str, object],
) -> CandidateEducation:
    item = CandidateEducation.objects.select_for_update().filter(pk=item_id, profile=profile).first()
    if item is None:
        raise CandidateNotFoundError("Education record not found.")
    for key, value in validated_data.items():
        setattr(item, key, value)
    item.save()
    return item


@transaction.atomic
def delete_candidate_education(profile: JobSeekerProfile, *, item_id: UUID) -> None:
    deleted, _ = CandidateEducation.objects.filter(pk=item_id, profile=profile).delete()
    if deleted == 0:
        raise CandidateNotFoundError("Education record not found.")


@transaction.atomic
def create_candidate_experience(
    profile: JobSeekerProfile,
    *,
    validated_data: dict[str, object],
) -> CandidateExperience:
    locked_profile = _lock_profile(profile)
    if CandidateExperience.objects.filter(profile=locked_profile).count() >= MAX_CANDIDATE_EXPERIENCE:
        raise CandidateDomainError(
            f"You can add up to {MAX_CANDIDATE_EXPERIENCE} experience records to your profile."
        )
    return CandidateExperience.objects.create(profile=locked_profile, **validated_data)


@transaction.atomic
def update_candidate_experience(
    profile: JobSeekerProfile,
    *,
    item_id: UUID,
    validated_data: dict[str, object],
) -> CandidateExperience:
    item = CandidateExperience.objects.select_for_update().filter(pk=item_id, profile=profile).first()
    if item is None:
        raise CandidateNotFoundError("Experience record not found.")
    for key, value in validated_data.items():
        setattr(item, key, value)
    item.save()
    return item


@transaction.atomic
def delete_candidate_experience(profile: JobSeekerProfile, *, item_id: UUID) -> None:
    deleted, _ = CandidateExperience.objects.filter(pk=item_id, profile=profile).delete()
    if deleted == 0:
        raise CandidateNotFoundError("Experience record not found.")

