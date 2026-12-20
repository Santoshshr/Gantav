"""PostgreSQL regression, privacy, and concurrency tests for Phase 7.1.4.2 candidate profiles."""
from __future__ import annotations

import threading
from datetime import date, timedelta

import pytest
from django.core.cache import cache
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.db.models import ProtectedError, Value
from django.db.models.functions import Lower
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User, UserRole
from apps.applications.models import JobApplication
from apps.applications.services import submit_application
from apps.candidates.models import (
    CandidateEducation,
    CandidateExperience,
    CandidateSkill,
    JobSeekerProfile,
    SkillProficiency,
)
from apps.candidates.services import (
    CandidateConflictError,
    CandidateDomainError,
    add_candidate_skill,
    create_candidate_education,
    create_candidate_experience,
    submit_skill_suggestion,
)
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.jobs.models import (
    EducationLevel,
    EmploymentType,
    JobCategory,
    JobPosting,
    JobStatus,
    SalaryPeriod,
    Skill,
    SkillOrigin,
    SkillSuggestion,
    SkillSuggestionStatus,
    WorkplaceType,
)
from apps.jobs.services import (
    approve_skill_suggestion,
    reject_skill_suggestion,
    set_skills_candidate_selectability,
)

pytestmark = pytest.mark.django_db


def _make_seeker(
    email: str,
    *,
    full_name: str = "Aarav Shrestha",
    verified: bool = True,
    status: str = AccountStatus.ACTIVE,
) -> tuple[User, JobSeekerProfile]:
    user = User.objects.create_user(
        email=email,
        password="StrongPassword!123",
        full_name=full_name,
        role=UserRole.JOB_SEEKER,
        is_email_verified=verified,
        account_status=status,
    )
    profile = JobSeekerProfile.objects.create(user=user, full_name=full_name)
    return user, profile


def _make_superadmin(email: str = "superadmin@gantav.test") -> User:
    return User.objects.create_superuser(
        email=email,
        password="SuperPassword!123",
        full_name="Platform Superadmin",
    )


def _auth_client(user: User, *, enforce_csrf: bool = False) -> APIClient:
    client = APIClient(enforce_csrf_checks=enforce_csrf)
    client.force_authenticate(user=user)
    return client


def _make_selectable_skill(name: str, slug: str, *, origin: str = SkillOrigin.ADMIN_CURATED) -> Skill:
    return Skill.objects.create(
        name=name,
        slug=slug,
        origin=origin,
        is_candidate_selectable=True,
    )


# ---------------------------------------------------------------------------
# 1. Auth, RBAC, Verification, CSRF, Strict Allowlist & Profile Completion
# ---------------------------------------------------------------------------


def test_candidate_profile_auth_rbac_verification_and_csrf():
    cache.clear()
    anon = APIClient()
    assert anon.get("/api/v1/profiles/job-seeker/me/").status_code in (401, 403)
    assert anon.get("/api/v1/profiles/job-seeker/skills/").status_code in (401, 403)
    assert anon.get("/api/v1/profiles/job-seeker/education/").status_code in (401, 403)
    assert anon.get("/api/v1/profiles/job-seeker/experience/").status_code in (401, 403)
    assert anon.get("/api/v1/profiles/job-seeker/skill-suggestions/").status_code in (401, 403)

    employer = User.objects.create_user(
        email="emp-rbac@gantav.test",
        password="StrongPassword!123",
        full_name="Employer User",
        role=UserRole.EMPLOYER,
        is_email_verified=True,
        account_status=AccountStatus.ACTIVE,
    )
    assert _auth_client(employer).get("/api/v1/profiles/job-seeker/me/").status_code == 403

    superadmin = _make_superadmin("sa-rbac@gantav.test")
    assert _auth_client(superadmin).get("/api/v1/profiles/job-seeker/me/").status_code == 403

    suspended, _ = _make_seeker("susp@gantav.test", status=AccountStatus.SUSPENDED)
    assert _auth_client(suspended).get("/api/v1/profiles/job-seeker/me/").status_code == 403

    unverified, _ = _make_seeker("unver@gantav.test", verified=False, status=AccountStatus.UNVERIFIED)
    unver_client = _auth_client(unverified)
    assert unver_client.get("/api/v1/profiles/job-seeker/me/").status_code == 200
    assert unver_client.patch(
        "/api/v1/profiles/job-seeker/me/",
        {"headline": "Blocked"},
        format="json",
    ).status_code == 403
    assert unver_client.post(
        "/api/v1/profiles/job-seeker/skill-suggestions/",
        {"proposed_name": "Elixir"},
        format="json",
    ).status_code == 403

    # Real session login + enforce_csrf_checks=True without CSRF token -> 403
    verified_user, _ = _make_seeker("csrf@gantav.test")
    csrf_client = APIClient(enforce_csrf_checks=True)
    assert csrf_client.login(email=verified_user.email, password="StrongPassword!123")
    resp = csrf_client.patch(
        "/api/v1/profiles/job-seeker/me/",
        {"headline": "No CSRF"},
        format="json",
    )
    assert resp.status_code == 403


def test_profile_strict_allowlist_and_completion_unchanged_d1():
    cache.clear()
    user, profile = _make_seeker("d1@gantav.test")
    client = _auth_client(user)

    baseline_completion = profile.profile_completion
    assert baseline_completion == 12  # round(1/8 * 100) = 12

    # Spoofed / disallowed fields rejected
    for bad_payload in (
        {"is_phone_verified": True},
        {"expected_salary_currency": "USD"},
        {"user": str(user.pk)},
        {"unexpected_key": "value"},
    ):
        resp = client.patch("/api/v1/profiles/job-seeker/me/", bad_payload, format="json")
        assert resp.status_code == 400

    # Adding phone and salary does NOT alter profile_completion (D1)
    resp = client.patch(
        "/api/v1/profiles/job-seeker/me/",
        {
            "phone_number": "9841-234567",
            "expected_salary_amount": 120000,
            "expected_salary_period": SalaryPeriod.MONTHLY,
        },
        format="json",
    )
    assert resp.status_code == 200
    assert resp.data["profile_completion"] == baseline_completion
    assert resp.data["phone_number"] == "+9779841234567"
    assert resp.data["is_phone_verified"] is False
    assert resp.data["expected_salary_currency"] == "NPR"
    assert resp.data["expected_salary_amount"] == 120000
    assert resp.data["expected_salary_period"] == SalaryPeriod.MONTHLY


# ---------------------------------------------------------------------------
# 2. Phone Normalization, Unverified Invariant & DB CheckConstraint
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw_input,expected",
    [
        ("9841-234567", "+9779841234567"),
        ("9761234567", "+9779761234567"),
        ("9611234567", "+9779611234567"),
        ("01-4221234", "+97714221234"),
        ("(061) 520123", "+97761520123"),
        ("+977 980-1234567", "+9779801234567"),
        ("+977 1 4221234", "+97714221234"),
        ("+1 (415) 555-2671", "+14155552671"),
        ("+61 412 345 678", "+61412345678"),
        ("", ""),
        (None, ""),
    ],
)
def test_phone_normalization_accepted(raw_input, expected):
    cache.clear()
    user, _ = _make_seeker(f"phone-ok-{abs(hash(str(raw_input))) % 100000}@gantav.test")
    client = _auth_client(user)
    resp = client.patch("/api/v1/profiles/job-seeker/me/", {"phone_number": raw_input}, format="json")
    assert resp.status_code == 200
    assert resp.data["phone_number"] == expected
    assert resp.data["is_phone_verified"] is False


@pytest.mark.parametrize(
    "bad_input",
    [
        "009779841234567",
        "9779841234567",
        "+97709841234567",
        "+977014221234",
        "09841234567",
        "984123456",
        "+97712345",
        "+12345",
        "+1234567890123456",
        "98412abc67",
        "9841234567\n",
    ],
)
def test_phone_normalization_rejected(bad_input):
    cache.clear()
    user, _ = _make_seeker(f"phone-bad-{abs(hash(bad_input)) % 100000}@gantav.test")
    client = _auth_client(user)
    resp = client.patch("/api/v1/profiles/job-seeker/me/", {"phone_number": bad_input}, format="json")
    assert resp.status_code == 400


def test_phone_unverified_db_constraint_blocks_all_orm_write_paths():
    user_empty, profile_empty = _make_seeker("phone-db-empty@gantav.test")
    user_set, profile_set = _make_seeker("phone-db-set@gantav.test")
    profile_set.phone_number = "+9779841234567"
    profile_set.save(update_fields=["phone_number", "updated_at"])

    # Direct update() with empty or non-empty phone_number -> IntegrityError
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobSeekerProfile.objects.filter(pk=profile_empty.pk).update(is_phone_verified=True)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobSeekerProfile.objects.filter(pk=profile_set.pk).update(is_phone_verified=True)

    # save() -> IntegrityError
    profile_set.is_phone_verified = True
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            profile_set.save(update_fields=["is_phone_verified"])

    # bulk_update() -> IntegrityError
    profile_set.refresh_from_db()
    profile_set.is_phone_verified = True
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobSeekerProfile.objects.bulk_update([profile_set], ["is_phone_verified"])

    # create() -> IntegrityError
    user_new = User.objects.create_user(
        email="phone-db-new@gantav.test",
        password="StrongPassword!123",
        full_name="New Seeker",
        role=UserRole.JOB_SEEKER,
    )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobSeekerProfile.objects.create(
                user=user_new,
                full_name="New Seeker",
                phone_number="+9779841234567",
                is_phone_verified=True,
            )


# ---------------------------------------------------------------------------
# 3. Expected Salary Pairing & DB Constraints
# ---------------------------------------------------------------------------


def test_expected_salary_validation_and_db_constraints():
    cache.clear()
    user, profile = _make_seeker("salary@gantav.test")
    client = _auth_client(user)

    # Amount without period -> 400
    assert (
        client.patch("/api/v1/profiles/job-seeker/me/", {"expected_salary_amount": 80000}, format="json").status_code
        == 400
    )
    # Period without amount -> 400
    assert (
        client.patch(
            "/api/v1/profiles/job-seeker/me/",
            {"expected_salary_period": SalaryPeriod.MONTHLY},
            format="json",
        ).status_code
        == 400
    )
    # Zero, negative, int4 overflow -> 400
    for bad_amount in (0, -5000, 2147483648):
        assert (
            client.patch(
                "/api/v1/profiles/job-seeker/me/",
                {"expected_salary_amount": bad_amount, "expected_salary_period": SalaryPeriod.YEARLY},
                format="json",
            ).status_code
            == 400
        )

    # Large valid NPR amount (no arbitrary 100M cap) -> 200
    resp = client.patch(
        "/api/v1/profiles/job-seeker/me/",
        {"expected_salary_amount": 150000000, "expected_salary_period": SalaryPeriod.YEARLY},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.data["expected_salary_amount"] == 150000000

    # Unrelated PATCH preserves valid salary pair
    resp2 = client.patch("/api/v1/profiles/job-seeker/me/", {"headline": "Senior Engineer"}, format="json")
    assert resp2.status_code == 200
    assert resp2.data["expected_salary_amount"] == 150000000
    assert resp2.data["expected_salary_period"] == SalaryPeriod.YEARLY

    # Clearing only amount without clearing period -> 400
    assert (
        client.patch("/api/v1/profiles/job-seeker/me/", {"expected_salary_amount": None}, format="json").status_code
        == 400
    )
    # Clearing both -> 200
    resp3 = client.patch(
        "/api/v1/profiles/job-seeker/me/",
        {"expected_salary_amount": None, "expected_salary_period": ""},
        format="json",
    )
    assert resp3.status_code == 200
    assert resp3.data["expected_salary_amount"] is None
    assert resp3.data["expected_salary_period"] == ""

    # DB constraints enforce pairing and currency
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobSeekerProfile.objects.filter(pk=profile.pk).update(
                expected_salary_amount=50000, expected_salary_period=""
            )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobSeekerProfile.objects.filter(pk=profile.pk).update(
                expected_salary_amount=None, expected_salary_period=SalaryPeriod.MONTHLY
            )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobSeekerProfile.objects.filter(pk=profile.pk).update(expected_salary_currency="USD")


# ---------------------------------------------------------------------------
# 4. Public Skill Search, Candidate Skills CRUD, Caps, IDOR & Prefetch
# ---------------------------------------------------------------------------


def test_public_skill_search_filters_selectable_and_ranks_prefix():
    cache.clear()
    _make_selectable_skill("Python", "python")
    _make_selectable_skill("PyTorch", "pytorch")
    _make_selectable_skill("NumPy", "numpy")
    Skill.objects.create(
        name="Python Internal",
        slug="python-internal",
        origin=SkillOrigin.EMPLOYER_AUTO,
        is_candidate_selectable=False,
    )
    Skill.objects.create(
        name="Legacy Py",
        slug="legacy-py",
        origin=SkillOrigin.LEGACY_UNREVIEWED,
        is_candidate_selectable=False,
    )

    anon = APIClient()
    resp = anon.get("/api/v1/jobs/skills/?q=py&limit=100")
    assert resp.status_code == 200
    names = [item["name"] for item in resp.data]
    assert names == ["Python", "PyTorch", "NumPy"]
    assert "Python Internal" not in names
    assert "Legacy Py" not in names


def test_candidate_skills_crud_idor_protect_and_nested_prefetch(django_assert_num_queries):
    cache.clear()
    user_a, profile_a = _make_seeker("skills-a@gantav.test")
    user_b, _ = _make_seeker("skills-b@gantav.test")
    client_a = _auth_client(user_a)
    client_b = _auth_client(user_b)

    py = _make_selectable_skill("Python", "python")
    hidden = Skill.objects.create(
        name="Hidden Tag",
        slug="hidden-tag",
        origin=SkillOrigin.EMPLOYER_AUTO,
        is_candidate_selectable=False,
    )

    # Non-selectable skill returns 404 (no existence leak)
    assert (
        client_a.post("/api/v1/profiles/job-seeker/skills/", {"skill_id": str(hidden.pk)}, format="json").status_code
        == 404
    )

    # Attach selectable skill
    created = client_a.post(
        "/api/v1/profiles/job-seeker/skills/",
        {"skill_id": str(py.pk), "proficiency": SkillProficiency.ADVANCED, "years_experience": 4},
        format="json",
    )
    assert created.status_code == 201
    item_id = created.data["id"]

    # Duplicate -> 409
    assert (
        client_a.post("/api/v1/profiles/job-seeker/skills/", {"skill_id": str(py.pk)}, format="json").status_code
        == 409
    )

    # Cross-user IDOR -> 404
    assert (
        client_b.patch(
            f"/api/v1/profiles/job-seeker/skills/{item_id}/",
            {"proficiency": SkillProficiency.EXPERT},
            format="json",
        ).status_code
        == 404
    )
    assert client_b.delete(f"/api/v1/profiles/job-seeker/skills/{item_id}/").status_code == 404

    # Owner PATCH
    updated = client_a.patch(
        f"/api/v1/profiles/job-seeker/skills/{item_id}/",
        {"proficiency": SkillProficiency.EXPERT, "years_experience": 5},
        format="json",
    )
    assert updated.status_code == 200
    assert updated.data["proficiency"] == SkillProficiency.EXPERT

    # Cannot delete canonical Skill referenced by CandidateSkill (PROTECT)
    with pytest.raises(ProtectedError):
        py.delete()

    # Owner GET /me/ prefetches skills, education, experience in bounded queries (4 queries: profile+user + 3 prefetches)
    with django_assert_num_queries(4):
        me_resp = client_a.get("/api/v1/profiles/job-seeker/me/")
    assert me_resp.status_code == 200
    assert len(me_resp.data["skills"]) == 1
    assert me_resp.data["skills"][0]["skill"]["name"] == "Python"
    assert me_resp.data["education"] == []
    assert me_resp.data["experience"] == []

    # Owner DELETE removes association without deleting canonical Skill
    assert client_a.delete(f"/api/v1/profiles/job-seeker/skills/{item_id}/").status_code == 204
    assert Skill.objects.filter(pk=py.pk).exists()
    assert not CandidateSkill.objects.filter(pk=item_id).exists()


# ---------------------------------------------------------------------------
# 5. Education & Experience CRUD, Date Invariants, IDOR & Caps
# ---------------------------------------------------------------------------


def test_education_and_experience_crud_date_invariants_and_idor():
    cache.clear()
    user_a, profile_a = _make_seeker("hist-a@gantav.test")
    user_b, _ = _make_seeker("hist-b@gantav.test")
    client_a = _auth_client(user_a)
    client_b = _auth_client(user_b)
    today = timezone.localdate()
    future = (today + timedelta(days=10)).isoformat()

    # Education invalid cases
    for bad in (
        {
            "institution": "TU",
            "degree_title": "BSc CSIT",
            "education_level": EducationLevel.NONE,
            "start_date": "2020-01-01",
            "end_date": "2024-01-01",
            "is_current": False,
        },
        {
            "institution": "TU",
            "degree_title": "BSc CSIT",
            "start_date": "2020-01-01",
            "end_date": None,
            "is_current": False,  # incomplete completed record rejected
        },
        {
            "institution": "TU",
            "degree_title": "BSc CSIT",
            "start_date": "2020-01-01",
            "end_date": "2024-01-01",
            "is_current": True,  # current with end_date rejected
        },
        {
            "institution": "TU",
            "degree_title": "BSc CSIT",
            "start_date": "2023-05-01",
            "end_date": "2022-05-01",
            "is_current": False,
        },
        {
            "institution": "TU",
            "degree_title": "BSc CSIT",
            "start_date": future,
            "end_date": None,
            "is_current": True,
        },
        {
            "institution": "TU",
            "degree_title": "BSc CSIT",
            "start_date": "2023-01-01",
            "end_date": future,
            "is_current": False,
        },
    ):
        assert client_a.post("/api/v1/profiles/job-seeker/education/", bad, format="json").status_code == 400

    # Valid current & completed education
    edu_resp = client_a.post(
        "/api/v1/profiles/job-seeker/education/",
        {
            "institution": "Tribhuvan University",
            "education_level": EducationLevel.BACHELORS,
            "degree_title": "BSc CSIT",
            "field_of_study": "Computer Science",
            "start_date": "2019-09-01",
            "end_date": "2023-09-01",
            "is_current": False,
            "grade_or_score": "3.8 GPA",
        },
        format="json",
    )
    assert edu_resp.status_code == 201
    edu_id = edu_resp.data["id"]

    # IDOR blocked
    assert client_b.patch(f"/api/v1/profiles/job-seeker/education/{edu_id}/", {"grade_or_score": "4.0"}, format="json").status_code == 404
    assert client_b.delete(f"/api/v1/profiles/job-seeker/education/{edu_id}/").status_code == 404

    # DB constraint blocks contradictory education
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            CandidateEducation.objects.create(
                profile=profile_a,
                institution="KU",
                degree_title="BE",
                start_date=date(2020, 1, 1),
                end_date=None,
                is_current=False,
            )

    # Experience valid & invalid
    assert (
        client_a.post(
            "/api/v1/profiles/job-seeker/experience/",
            {
                "company_name": "Acme Nepal",
                "job_title": "Backend Engineer",
                "start_date": "2022-01-01",
                "end_date": None,
                "is_current": False,
            },
            format="json",
        ).status_code
        == 400
    )

    exp_resp = client_a.post(
        "/api/v1/profiles/job-seeker/experience/",
        {
            "company_name": "Himalayan Tech",
            "job_title": "Software Engineer",
            "employment_type": EmploymentType.FULL_TIME,
            "location": "Kathmandu",
            "start_date": "2023-10-01",
            "end_date": None,
            "is_current": True,
        },
        format="json",
    )
    assert exp_resp.status_code == 201
    exp_id = exp_resp.data["id"]

    assert client_b.delete(f"/api/v1/profiles/job-seeker/experience/{exp_id}/").status_code == 404
    assert client_a.delete(f"/api/v1/profiles/job-seeker/experience/{exp_id}/").status_code == 204
    assert client_a.delete(f"/api/v1/profiles/job-seeker/education/{edu_id}/").status_code == 204

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            CandidateExperience.objects.create(
                profile=profile_a,
                company_name="Acme",
                job_title="Dev",
                start_date=date(2022, 1, 1),
                end_date=date(2021, 1, 1),
                is_current=False,
            )


# ---------------------------------------------------------------------------
# 6. Skill Suggestions, Moderation Lifecycle & No Auto-Attachment (D5)
# ---------------------------------------------------------------------------


def test_skill_suggestion_lifecycle_privacy_and_manual_attach_d5():
    cache.clear()
    user_a, profile_a = _make_seeker("sugg-a@gantav.test")
    user_b, _ = _make_seeker("sugg-b@gantav.test")
    superadmin = _make_superadmin("sa-sugg@gantav.test")
    client_a = _auth_client(user_a)
    client_b = _auth_client(user_b)

    selectable = _make_selectable_skill("Django", "django")
    hidden_emp = Skill.objects.create(
        name="FastAPI",
        slug="fastapi",
        origin=SkillOrigin.EMPLOYER_AUTO,
        is_candidate_selectable=False,
    )

    # Suggesting an already-selectable skill -> 409 with existing_skill
    dup_catalog = client_a.post(
        "/api/v1/profiles/job-seeker/skill-suggestions/",
        {"proposed_name": "  django  "},
        format="json",
    )
    assert dup_catalog.status_code == 409
    assert dup_catalog.data["existing_skill"]["id"] == str(selectable.pk)

    # Suggesting an unapproved EMPLOYER_AUTO skill -> 201 (does NOT leak hidden skill)
    sugg_resp = client_a.post(
        "/api/v1/profiles/job-seeker/skill-suggestions/",
        {"proposed_name": "FastAPI"},
        format="json",
    )
    assert sugg_resp.status_code == 201
    sugg_id = sugg_resp.data["id"]

    # Duplicate pending -> 409
    assert (
        client_a.post(
            "/api/v1/profiles/job-seeker/skill-suggestions/",
            {"proposed_name": "  fastapi "},
            format="json",
        ).status_code
        == 409
    )

    # User B cannot see User A's suggestions
    assert client_b.get("/api/v1/profiles/job-seeker/skill-suggestions/").data == []

    # Approve suggestion -> activates hidden_emp (preserving id/slug/origin), ZERO auto-attached CandidateSkill
    skill, count = approve_skill_suggestion(sugg_id, reviewer=superadmin)
    assert count == 1
    assert skill.pk == hidden_emp.pk
    assert skill.origin == SkillOrigin.EMPLOYER_AUTO
    assert skill.is_candidate_selectable is True
    assert CandidateSkill.objects.filter(profile=profile_a).count() == 0

    # Candidate manually attaches approved skill
    attach = client_a.post(
        "/api/v1/profiles/job-seeker/skills/",
        {"skill_id": str(skill.pk)},
        format="json",
    )
    assert attach.status_code == 201

    # Reject + resubmit preserves rejected history
    rej_resp = client_a.post(
        "/api/v1/profiles/job-seeker/skill-suggestions/",
        {"proposed_name": "ObscureTool"},
        format="json",
    )
    assert rej_resp.status_code == 201
    rej_id = rej_resp.data["id"]
    reject_skill_suggestion(rej_id, reviewer=superadmin, reason="Too ambiguous.")

    resub = client_a.post(
        "/api/v1/profiles/job-seeker/skill-suggestions/",
        {"proposed_name": "ObscureTool"},
        format="json",
    )
    assert resub.status_code == 201
    assert SkillSuggestion.objects.filter(submitted_by=user_a, normalized_name="obscuretool").count() == 2

    # Revocation hides skill without deleting CandidateSkill; re-suggestion works
    set_skills_candidate_selectability(skill_ids=[skill.pk], selectable=False)
    assert CandidateSkill.objects.filter(profile=profile_a, skill=skill).exists()
    assert (
        client_b.post("/api/v1/profiles/job-seeker/skills/", {"skill_id": str(skill.pk)}, format="json").status_code
        == 404
    )
    re_sugg = client_b.post(
        "/api/v1/profiles/job-seeker/skill-suggestions/",
        {"proposed_name": "FastAPI"},
        format="json",
    )
    assert re_sugg.status_code == 201


# ---------------------------------------------------------------------------
# 7. Employer-Facing Privacy Regression (Phone & Salary Never Leak)
# ---------------------------------------------------------------------------


def test_employer_application_snapshot_and_apis_never_expose_phone_or_salary():
    cache.clear()
    seeker_user, profile = _make_seeker("priv-seeker@gantav.test")
    profile.headline = "Backend Engineer"
    profile.phone_number = "+9779841999888"
    profile.expected_salary_amount = 185000
    profile.expected_salary_period = SalaryPeriod.MONTHLY
    profile.save()

    skill = _make_selectable_skill("PostgreSQL", "postgresql")
    CandidateSkill.objects.create(profile=profile, skill=skill)
    CandidateEducation.objects.create(
        profile=profile,
        institution="TU",
        degree_title="BSc CSIT",
        start_date=date(2019, 1, 1),
        end_date=date(2023, 1, 1),
        is_current=False,
    )
    CandidateExperience.objects.create(
        profile=profile,
        company_name="TechCo",
        job_title="Engineer",
        start_date=date(2023, 2, 1),
        end_date=None,
        is_current=True,
    )

    owner_user = User.objects.create_user(
        email="priv-owner@gantav.test",
        password="StrongPassword!123",
        full_name="Org Owner",
        role=UserRole.EMPLOYER,
        is_email_verified=True,
        account_status=AccountStatus.ACTIVE,
    )
    viewer_user = User.objects.create_user(
        email="priv-viewer@gantav.test",
        password="StrongPassword!123",
        full_name="Org Viewer",
        role=UserRole.EMPLOYER,
        is_email_verified=True,
        account_status=AccountStatus.ACTIVE,
    )
    org = EmployerOrganization.objects.create(
        name="Privacy Org",
        slug="privacy-org",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    EmployerMembership.objects.create(user=owner_user, organization=org, role=MembershipRole.OWNER)
    EmployerMembership.objects.create(user=viewer_user, organization=org, role=MembershipRole.VIEWER)
    category = JobCategory.objects.create(name="Engineering", slug="engineering")
    job = JobPosting.objects.create(
        organization=org,
        created_by=owner_user,
        updated_by=owner_user,
        title="Backend Developer",
        slug="backend-developer-priv",
        description="Build reliable Django services for Nepal job seekers.",
        category=category,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=timezone.now(),
    )

    app = submit_application(candidate_user=seeker_user, job=job, cover_letter="Interested.")
    app.refresh_from_db()

    forbidden_keys = {
        "phone_number",
        "is_phone_verified",
        "expected_salary_amount",
        "expected_salary_period",
        "expected_salary_currency",
    }
    assert forbidden_keys.isdisjoint(app.candidate_snapshot.keys())

    for emp_user in (owner_user, viewer_user):
        emp_client = _auth_client(emp_user)
        list_resp = emp_client.get("/api/v1/employer/applications/")
        assert list_resp.status_code == 200
        detail_resp = emp_client.get(f"/api/v1/employer/applications/{app.pk}/")
        assert detail_resp.status_code == 200
        serialized_blob = str(list_resp.data) + str(detail_resp.data)
        for token in (
            "phone_number",
            "is_phone_verified",
            "expected_salary",
            "9841999888",
            "185000",
        ):
            assert token not in serialized_blob


# ---------------------------------------------------------------------------
# 8. Barrier-Synchronized PostgreSQL Concurrency Tests (Caps & Duplicates)
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_concurrent_candidate_skill_cap_and_duplicate_enforced():
    user, profile = _make_seeker("conc-cap@gantav.test")
    skills = [_make_selectable_skill(f"Skill {i}", f"skill-{i}") for i in range(31)]
    for s in skills[:29]:
        CandidateSkill.objects.create(profile=profile, skill=s)

    barrier = threading.Barrier(2, timeout=10)
    results: list[str] = []
    lock = threading.Lock()

    def worker(target_skill_id):
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier.wait()
            try:
                add_candidate_skill(profile, skill_id=target_skill_id)
                outcome = "created"
            except CandidateConflictError:
                outcome = "conflict"
            except CandidateDomainError:
                outcome = "cap"
            with lock:
                results.append(outcome)
        finally:
            connection.close()

    t1 = threading.Thread(target=worker, args=(skills[29].pk,))
    t2 = threading.Thread(target=worker, args=(skills[30].pk,))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert sorted(results) == ["cap", "created"]
    assert CandidateSkill.objects.filter(profile=profile).count() == 30


@pytest.mark.django_db(transaction=True)
def test_concurrent_education_and_experience_caps_and_suggestion_duplicate():
    user, profile = _make_seeker("conc-hist@gantav.test")
    for i in range(14):
        CandidateEducation.objects.create(
            profile=profile,
            institution=f"Inst {i}",
            degree_title=f"Deg {i}",
            start_date=date(2015, 1, 1),
            end_date=date(2016, 1, 1),
            is_current=False,
        )
    for i in range(19):
        CandidateExperience.objects.create(
            profile=profile,
            company_name=f"Comp {i}",
            job_title=f"Role {i}",
            start_date=date(2017, 1, 1),
            end_date=date(2018, 1, 1),
            is_current=False,
        )

    def run_pair(fn, arg1, arg2):
        barrier = threading.Barrier(2, timeout=10)
        out: list[str] = []
        lk = threading.Lock()

        def w(arg):
            close_old_connections()
            try:
                with connection.cursor() as cur:
                    cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
                barrier.wait()
                try:
                    fn(arg)
                    res = "ok"
                except CandidateConflictError:
                    res = "conflict"
                except CandidateDomainError:
                    res = "cap"
                with lk:
                    out.append(res)
            finally:
                connection.close()

        t1 = threading.Thread(target=w, args=(arg1,))
        t2 = threading.Thread(target=w, args=(arg2,))
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)
        return sorted(out)

    edu_out = run_pair(
        lambda idx: create_candidate_education(
            profile,
            validated_data={
                "institution": f"Race Inst {idx}",
                "degree_title": "BSc",
                "start_date": date(2020, 1, 1),
                "end_date": date(2021, 1, 1),
                "is_current": False,
            },
        ),
        1,
        2,
    )
    assert edu_out == ["cap", "ok"]
    assert CandidateEducation.objects.filter(profile=profile).count() == 15

    exp_out = run_pair(
        lambda idx: create_candidate_experience(
            profile,
            validated_data={
                "company_name": f"Race Comp {idx}",
                "job_title": "Dev",
                "start_date": date(2020, 1, 1),
                "end_date": date(2021, 1, 1),
                "is_current": False,
            },
        ),
        1,
        2,
    )
    assert exp_out == ["cap", "ok"]
    assert CandidateExperience.objects.filter(profile=profile).count() == 20

    sugg_out = run_pair(
        lambda name: submit_skill_suggestion(profile, proposed_name=name),
        "Kubernetes",
        " kubernetes ",
    )
    assert sugg_out == ["conflict", "ok"]
    assert (
        SkillSuggestion.objects.annotate(_n=Lower("normalized_name"))
        .filter(submitted_by=user, _n=Lower(Value("kubernetes")), status=SkillSuggestionStatus.PENDING)
        .count()
        == 1
    )

