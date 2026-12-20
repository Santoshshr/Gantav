"""Comprehensive Phase 5.2 tests for locations, jobs, RBAC, moderation, PostgreSQL FTS, and expiry."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User, UserRole
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.jobs.models import (
    EmploymentType,
    JobCategory,
    JobExperienceLevel,
    JobPosting,
    JobStatus,
    JobStatusHistory,
    SalaryVisibility,
    WorkplaceType,
)
from apps.jobs.tasks import expire_overdue_jobs_task
from apps.locations.models import District, Municipality, Province

STRONG_PASSWORD = "Gantav!JobsTest2026"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    cache.clear()


@pytest.fixture
def base_marketplace_data():
    call_command("seed_nepal_locations")
    bagmati = Province.objects.get(slug="bagmati")
    kathmandu = District.objects.get(slug="kathmandu")
    ktm_metro = Municipality.objects.get(district=kathmandu, slug="kathmandu-metropolitan-city")
    kaski = District.objects.get(slug="kaski")

    category = JobCategory.objects.create(
        name="Software Engineering",
        slug="software-engineering",
        description="Backend, frontend, and full-stack roles",
    )
    return {
        "bagmati": bagmati,
        "kathmandu": kathmandu,
        "ktm_metro": ktm_metro,
        "kaski": kaski,
        "category": category,
    }


def _make_employer(
    email: str,
    org_name: str,
    *,
    org_status: str = OrganizationVerificationStatus.VERIFIED,
    membership_role: str = MembershipRole.OWNER,
    verified_email: bool = True,
) -> tuple[User, EmployerOrganization, APIClient]:
    user = User.objects.create_user(
        email=email,
        password=STRONG_PASSWORD,
        full_name="Employer User",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE if verified_email else AccountStatus.UNVERIFIED,
        is_email_verified=verified_email,
    )
    org = EmployerOrganization.objects.create(
        name=org_name,
        slug=org_name.lower().replace(" ", "-"),
        industry="Information Technology",
        contact_email="private-hr@secret.com.np",
        contact_phone="+977-9800000000",
        headquarters_location="Kathmandu",
        verification_status=org_status,
    )
    EmployerMembership.objects.create(
        user=user,
        organization=org,
        role=membership_role,
        is_active=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return user, org, client


def _valid_job_payload(data: dict, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "title": "Senior Django Backend Engineer",
        "summary": "Build scalable Nepal-first marketplace APIs.",
        "description": "We are looking for a senior Django and PostgreSQL engineer to architect secure REST APIs.",
        "responsibilities": "Design models, review PRs, optimize queries.",
        "requirements": "3+ years Python, Django, DRF, PostgreSQL.",
        "category_id": str(data["category"].id),
        "industry": "Information Technology",
        "skills": ["Python", "Django", "PostgreSQL"],
        "employment_type": EmploymentType.FULL_TIME,
        "workplace_type": WorkplaceType.HYBRID,
        "experience_level": JobExperienceLevel.SENIOR,
        "vacancies": 2,
        "salary_currency": "NPR",
        "salary_min": 120000,
        "salary_max": 180000,
        "salary_visibility": SalaryVisibility.SHOW_RANGE,
        "district_id": str(data["kathmandu"].id),
        "municipality_id": str(data["ktm_metro"].id),
        "locality": "Sanepa",
        "application_deadline": (timezone.now() + timedelta(days=15)).isoformat(),
    }
    payload.update(overrides)
    return payload


@pytest.mark.django_db
def test_nepal_locations_seed_idempotency_and_public_apis(base_marketplace_data) -> None:
    # Re-running seed command is idempotent
    call_command("seed_nepal_locations")
    assert Province.objects.count() == 7
    assert District.objects.count() == 77
    assert Municipality.objects.count() == 17

    client = APIClient()
    provs = client.get(reverse("locations-provinces"))
    assert provs.status_code == 200
    assert len(provs.json()) == 7

    bagmati_dists = client.get(reverse("locations-districts"), {"province": "bagmati"})
    assert bagmati_dists.status_code == 200
    assert len(bagmati_dists.json()) == 13

    ktm_munis = client.get(reverse("locations-municipalities"), {"district": "kathmandu"})
    assert ktm_munis.status_code == 200
    assert any(m["slug"] == "kathmandu-metropolitan-city" for m in ktm_munis.json())


@pytest.mark.django_db
def test_employer_tenant_isolation_roles_and_mass_assignment_protection(base_marketplace_data) -> None:
    _user_a, org_a, client_a = _make_employer("owner.a@example.com", "Alpha Corp")
    _user_b, org_b, client_b = _make_employer("owner.b@example.com", "Beta Corp")

    # Unverified employer denied
    _unv, _unv_org, unv_client = _make_employer("unv@example.com", "Unv Corp", verified_email=False)
    assert unv_client.post(reverse("employer-job-list-create"), _valid_job_payload(base_marketplace_data), format="json").status_code == 403

    # Job seeker denied
    seeker = User.objects.create_user(
        email="seeker.jobs@example.com",
        password=STRONG_PASSWORD,
        full_name="Seeker",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    seeker_client = APIClient()
    seeker_client.force_authenticate(user=seeker)
    assert seeker_client.get(reverse("employer-job-list-create")).status_code == 403

    # Employer A creates job; injected status & promotional flags MUST be ignored
    payload = _valid_job_payload(
        base_marketplace_data,
        status=JobStatus.PUBLISHED,
        is_featured=True,
        is_urgent=True,
    )
    create_res = client_a.post(reverse("employer-job-list-create"), payload, format="json")
    assert create_res.status_code == 201
    job_a = create_res.json()
    assert job_a["status"] == JobStatus.DRAFT
    assert job_a["is_featured"] is False
    assert job_a["is_urgent"] is False
    assert job_a["organization_id"] == str(org_a.id)

    # Location hierarchy mismatch rejected (Kathmandu municipality + Kaski district)
    bad_loc = _valid_job_payload(
        base_marketplace_data,
        district_id=str(base_marketplace_data["kaski"].id),
        municipality_id=str(base_marketplace_data["ktm_metro"].id),
    )
    assert client_a.post(reverse("employer-job-list-create"), bad_loc, format="json").status_code == 400

    # Cross-org IDOR: Employer B cannot access, edit, submit, or create under Org A's UUID
    assert client_b.get(reverse("employer-job-detail", args=[job_a["id"]])).status_code == 404
    assert client_b.patch(reverse("employer-job-detail", args=[job_a["id"]]), {"title": "Hijacked"}, format="json").status_code == 404
    assert client_b.post(reverse("employer-job-submit", args=[job_a["id"]])).status_code == 404
    assert (
        client_b.post(
            reverse("employer-job-list-create"),
            _valid_job_payload(base_marketplace_data, organization_id=str(org_a.id)),
            format="json",
        ).status_code
        == 403
    )

    # VIEWER role: read allowed, write denied
    viewer = User.objects.create_user(
        email="viewer.a@example.com",
        password=STRONG_PASSWORD,
        full_name="Viewer",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    EmployerMembership.objects.create(user=viewer, organization=org_a, role=MembershipRole.VIEWER, is_active=True)
    viewer_client = APIClient()
    viewer_client.force_authenticate(user=viewer)
    assert viewer_client.get(reverse("employer-job-detail", args=[job_a["id"]])).status_code == 200
    assert viewer_client.patch(reverse("employer-job-detail", args=[job_a["id"]]), {"title": "Blocked"}, format="json").status_code == 403
    assert viewer_client.post(reverse("employer-job-submit", args=[job_a["id"]])).status_code == 403

    # RECRUITER role: edit & submit allowed, archive denied (owner/admin only)
    recruiter = User.objects.create_user(
        email="recruiter.a@example.com",
        password=STRONG_PASSWORD,
        full_name="Recruiter",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    EmployerMembership.objects.create(user=recruiter, organization=org_a, role=MembershipRole.RECRUITER, is_active=True)
    recruiter_client = APIClient()
    recruiter_client.force_authenticate(user=recruiter)
    assert recruiter_client.patch(reverse("employer-job-detail", args=[job_a["id"]]), {"vacancies": 3}, format="json").status_code == 200
    assert recruiter_client.post(reverse("employer-job-archive", args=[job_a["id"]])).status_code == 403


@pytest.mark.django_db
def test_publication_moderation_lifecycle_and_audit_history(base_marketplace_data) -> None:
    _u_pending, _org_pending, pending_client = _make_employer(
        "pending.org@example.com",
        "Pending Org",
        org_status=OrganizationVerificationStatus.PENDING,
    )
    _u_rejected, _org_rejected, rejected_client = _make_employer(
        "rejected.org@example.com",
        "Rejected Org",
        org_status=OrganizationVerificationStatus.REJECTED,
    )
    superadmin = User.objects.create_superuser(
        email="superadmin.jobs@gantav.com",
        password=STRONG_PASSWORD,
        full_name="Superadmin",
    )
    admin_client = APIClient()
    admin_client.force_authenticate(user=superadmin)

    # Rejected org cannot submit jobs
    rej_job = rejected_client.post(reverse("employer-job-list-create"), _valid_job_payload(base_marketplace_data), format="json").json()
    assert rejected_client.post(reverse("employer-job-submit", args=[rej_job["id"]])).status_code == 400

    # Pending org submits -> enters PENDING_REVIEW (not publicly visible)
    p_job = pending_client.post(reverse("employer-job-list-create"), _valid_job_payload(base_marketplace_data), format="json").json()
    sub_res = pending_client.post(reverse("employer-job-submit", args=[p_job["id"]]))
    assert sub_res.status_code == 200
    assert sub_res.json()["status"] == JobStatus.PENDING_REVIEW
    assert APIClient().get(reverse("public-job-detail", args=[p_job["slug"]])).status_code == 404

    # Non-superadmin blocked from moderation endpoints
    assert pending_client.post(reverse("admin-job-approve", args=[p_job["id"]])).status_code == 403

    # Superadmin rejects (mandatory reason enforced)
    assert admin_client.post(reverse("admin-job-reject", args=[p_job["id"]]), {"reason": ""}, format="json").status_code == 400
    rej_res = admin_client.post(
        reverse("admin-job-reject", args=[p_job["id"]]),
        {"reason": "Salary range and responsibilities need more detail."},
        format="json",
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["status"] == JobStatus.REJECTED

    # Employer resubmits -> Superadmin cannot approve while org is still PENDING
    assert pending_client.post(reverse("employer-job-submit", args=[p_job["id"]])).json()["status"] == JobStatus.PENDING_REVIEW
    blocked_approve = admin_client.post(
        reverse("admin-job-approve", args=[p_job["id"]]),
        {"reason": "Premature approval"},
        format="json",
    )
    assert blocked_approve.status_code == 400

    # Once Superadmin verifies the organization, Superadmin can approve the pending job -> PUBLISHED
    _org_pending.verification_status = OrganizationVerificationStatus.VERIFIED
    _org_pending.save(update_fields=["verification_status", "updated_at"])
    app_res = admin_client.post(reverse("admin-job-approve", args=[p_job["id"]]), {"reason": "Verified content"}, format="json")
    assert app_res.status_code == 200
    assert app_res.json()["status"] == JobStatus.PUBLISHED

    # Pause -> Reopen (now VERIFIED -> PUBLISHED) -> Close -> Archive -> Duplicate
    assert pending_client.post(reverse("employer-job-pause", args=[p_job["id"]])).json()["status"] == JobStatus.PAUSED
    assert APIClient().get(reverse("public-job-detail", args=[p_job["slug"]])).status_code == 404
    reopen_verified = pending_client.post(reverse("employer-job-reopen", args=[p_job["id"]]))
    assert reopen_verified.status_code == 200
    assert reopen_verified.json()["status"] == JobStatus.PUBLISHED
    assert APIClient().get(reverse("public-job-detail", args=[p_job["slug"]])).status_code == 200
    assert pending_client.post(reverse("employer-job-close", args=[p_job["id"]])).json()["status"] == JobStatus.CLOSED
    # Closed job cannot be edited
    assert pending_client.patch(reverse("employer-job-detail", args=[p_job["id"]]), {"title": "Blocked"}, format="json").status_code == 400
    assert pending_client.post(reverse("employer-job-archive", args=[p_job["id"]])).json()["status"] == JobStatus.ARCHIVED

    # Duplicate creates a fresh DRAFT
    dup = pending_client.post(reverse("employer-job-duplicate", args=[p_job["id"]]))
    assert dup.status_code == 201
    assert dup.json()["status"] == JobStatus.DRAFT
    assert dup.json()["id"] != p_job["id"]

    # Audit history recorded every transition
    assert JobStatusHistory.objects.filter(job_id=p_job["id"]).count() >= 7


@pytest.mark.django_db
def test_public_marketplace_fts_filters_privacy_and_view_dedupe(base_marketplace_data) -> None:
    _u, _org, client = _make_employer("verified.search@example.com", "Himalaya Cloud")

    # Create & publish a verified org job (direct publish)
    job_1 = client.post(
        reverse("employer-job-list-create"),
        _valid_job_payload(base_marketplace_data, salary_visibility=SalaryVisibility.HIDDEN),
        format="json",
    ).json()
    pub_1 = client.post(reverse("employer-job-submit", args=[job_1["id"]]))
    assert pub_1.status_code == 200
    assert pub_1.json()["status"] == JobStatus.PUBLISHED

    # Create & publish a remote frontend job in Pokhara
    job_2 = client.post(
        reverse("employer-job-list-create"),
        _valid_job_payload(
            base_marketplace_data,
            title="Next.js TypeScript Frontend Lead",
            description="Lead our Next.js App Router and Tailwind CSS marketplace engineering team.",
            skills=["TypeScript", "Next.js", "Tailwind"],
            workplace_type=WorkplaceType.REMOTE,
            district_id=None,
            municipality_id=None,
            salary_min=150000,
            salary_max=220000,
            salary_visibility=SalaryVisibility.SHOW_RANGE,
        ),
        format="json",
    ).json()
    assert client.post(reverse("employer-job-submit", args=[job_2["id"]])).json()["status"] == JobStatus.PUBLISHED

    anon = APIClient()

    # PostgreSQL FTS keyword search
    fts_res = anon.get(reverse("public-job-list"), {"q": "Django PostgreSQL"})
    assert fts_res.status_code == 200
    assert fts_res.json()["count"] == 1
    assert fts_res.json()["results"][0]["id"] == job_1["id"]

    # Salary visibility HIDDEN hides salary_min/max on public API, and private employer contacts never leak
    public_item = fts_res.json()["results"][0]
    assert public_item["salary_min"] is None
    assert public_item["salary_max"] is None
    assert "contact_email" not in public_item["organization"]
    assert "contact_phone" not in public_item["organization"]
    assert "rejection_reason" not in public_item

    # Skill update syncs search vector immediately
    client.patch(reverse("employer-job-detail", args=[job_1["id"]]), {"skills": ["Rust", "GraphQL"]}, format="json")
    skill_search = anon.get(reverse("public-job-list"), {"q": "Rust"})
    assert skill_search.json()["count"] == 1
    assert skill_search.json()["results"][0]["id"] == job_1["id"]

    # Location & workplace filters
    remote_res = anon.get(reverse("public-job-list"), {"workplace_type": "REMOTE"})
    assert remote_res.json()["count"] == 1
    assert remote_res.json()["results"][0]["id"] == job_2["id"]

    ktm_res = anon.get(reverse("public-job-list"), {"district": "kathmandu"})
    assert ktm_res.json()["count"] == 1
    assert ktm_res.json()["results"][0]["id"] == job_1["id"]

    # Categories endpoint includes accurate published count
    cats = anon.get(reverse("public-job-categories"))
    assert cats.status_code == 200
    assert cats.json()[0]["published_jobs_count"] == 2

    # View count deduplicated via Redis for repeated hits from same IP
    detail_url = reverse("public-job-detail", args=[job_2["slug"]])
    d1 = anon.get(detail_url)
    d2 = anon.get(detail_url)
    assert d1.status_code == 200
    assert d1.json()["views_count"] == 1
    assert d2.json()["views_count"] == 1


@pytest.mark.django_db
def test_job_expiry_celery_task_and_postgres_constraints(base_marketplace_data) -> None:
    _u, org, client = _make_employer("expiry.org@example.com", "Expiry Org")
    job = client.post(reverse("employer-job-list-create"), _valid_job_payload(base_marketplace_data), format="json").json()
    assert client.post(reverse("employer-job-submit", args=[job["id"]])).json()["status"] == JobStatus.PUBLISHED

    # Backdate application_deadline into the past
    JobPosting.objects.filter(id=job["id"]).update(application_deadline=timezone.now() - timedelta(hours=1))

    # Public API immediately excludes overdue job even before task runs
    assert APIClient().get(reverse("public-job-detail", args=[job["slug"]])).status_code == 404

    # Celery task expires overdue job idempotently and records JobStatusHistory
    first = expire_overdue_jobs_task()
    assert first["expired"] == 1
    assert JobPosting.objects.get(id=job["id"]).status == JobStatus.EXPIRED
    assert JobStatusHistory.objects.filter(job_id=job["id"], to_status=JobStatus.EXPIRED).exists()
    second = expire_overdue_jobs_task()
    assert second["expired"] == 0

    # PostgreSQL CheckConstraint: salary_max < salary_min rejected
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobPosting.objects.create(
                organization=org,
                category=base_marketplace_data["category"],
                title="Invalid Salary Job",
                slug="invalid-salary-job",
                description="Description text long enough for testing.",
                salary_min=200000,
                salary_max=100000,
            )

    # PostgreSQL CheckConstraint: PUBLISHED non-remote job without district rejected
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobPosting.objects.create(
                organization=org,
                category=base_marketplace_data["category"],
                title="Invalid Location Job",
                slug="invalid-location-job",
                description="Description text long enough for testing.",
                workplace_type=WorkplaceType.ONSITE,
                district=None,
                status=JobStatus.PUBLISHED,
            )


@pytest.mark.django_db
def test_multi_org_selection_and_membership_revocation(base_marketplace_data) -> None:
    user, org_a, client = _make_employer("multi.org@example.com", "Multi Org Alpha")
    org_b = EmployerOrganization.objects.create(
        name="Multi Org Beta",
        slug="multi-org-beta",
        industry="Finance",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    membership_b = EmployerMembership.objects.create(
        user=user,
        organization=org_b,
        role=MembershipRole.ADMIN,
        is_active=True,
    )

    # Create job explicitly in Org A and Org B
    job_a = client.post(
        reverse("employer-job-list-create"),
        _valid_job_payload(base_marketplace_data, title="Alpha Engineer", organization_id=str(org_a.id)),
        format="json",
    )
    assert job_a.status_code == 201
    assert job_a.json()["organization_id"] == str(org_a.id)

    job_b = client.post(
        reverse("employer-job-list-create"),
        _valid_job_payload(base_marketplace_data, title="Beta Analyst", organization_id=str(org_b.id)),
        format="json",
    )
    assert job_b.status_code == 201
    assert job_b.json()["organization_id"] == str(org_b.id)

    # Filter list explicitly by Org A vs Org B
    list_a = client.get(reverse("employer-job-list-create"), {"organization_id": str(org_a.id)}).json()
    assert list_a["count"] == 1
    assert list_a["results"][0]["id"] == job_a.json()["id"]

    list_b = client.get(reverse("employer-job-list-create"), {"organization_id": str(org_b.id)}).json()
    assert list_b["count"] == 1
    assert list_b["results"][0]["id"] == job_b.json()["id"]

    # Revoking Org B membership immediately blocks access to Org B's jobs
    membership_b.is_active = False
    membership_b.save(update_fields=["is_active", "updated_at"])
    assert client.get(reverse("employer-job-list-create"), {"organization_id": str(org_b.id)}).status_code == 403
    assert client.get(reverse("employer-job-detail", args=[job_b.json()["id"]])).status_code == 404


@pytest.mark.django_db
def test_moderation_bypass_prevented_for_pending_and_rejected_orgs(base_marketplace_data) -> None:
    _u_p, org_p, pending_client = _make_employer(
        "pending.edit@example.com",
        "Pending Edit Org",
        org_status=OrganizationVerificationStatus.PENDING,
    )
    _u_v, _org_v, verified_client = _make_employer(
        "verified.edit@example.com",
        "Verified Edit Org",
        org_status=OrganizationVerificationStatus.VERIFIED,
    )
    superadmin = User.objects.create_superuser(
        email="mod.bypass@gantav.com",
        password=STRONG_PASSWORD,
        full_name="Superadmin",
    )
    admin_client = APIClient()
    admin_client.force_authenticate(user=superadmin)

    # 1. PENDING org submits -> PENDING_REVIEW; cannot be approved until org is VERIFIED
    p_job = pending_client.post(reverse("employer-job-list-create"), _valid_job_payload(base_marketplace_data), format="json").json()
    assert pending_client.post(reverse("employer-job-submit", args=[p_job["id"]])).json()["status"] == JobStatus.PENDING_REVIEW
    assert admin_client.post(reverse("admin-job-approve", args=[p_job["id"]]), {"reason": "OK"}).status_code == 400

    # Verify org -> approve job -> PUBLISHED; if org reverts to PENDING, editing routes to PENDING_REVIEW & hides
    org_p.verification_status = OrganizationVerificationStatus.VERIFIED
    org_p.save(update_fields=["verification_status", "updated_at"])
    assert admin_client.post(reverse("admin-job-approve", args=[p_job["id"]]), {"reason": "OK"}).json()["status"] == JobStatus.PUBLISHED

    org_p.verification_status = OrganizationVerificationStatus.PENDING
    org_p.save(update_fields=["verification_status", "updated_at"])
    # Already hidden publicly because org is no longer VERIFIED
    assert APIClient().get(reverse("public-job-detail", args=[p_job["slug"]])).status_code == 404

    # 2. PENDING org edits PUBLISHED job -> MUST automatically transition to PENDING_REVIEW + hide from public API
    edited = pending_client.patch(
        reverse("employer-job-detail", args=[p_job["id"]]),
        {"title": "Modified After Approval"},
        format="json",
    )
    assert edited.status_code == 200
    assert edited.json()["status"] == JobStatus.PENDING_REVIEW
    assert APIClient().get(reverse("public-job-detail", args=[p_job["slug"]])).status_code == 404
    assert JobStatusHistory.objects.filter(
        job_id=p_job["id"],
        from_status=JobStatus.PUBLISHED,
        to_status=JobStatus.PENDING_REVIEW,
    ).exists()

    # 3. If org becomes REJECTED, it cannot edit or reopen any job
    org_p.verification_status = OrganizationVerificationStatus.VERIFIED
    org_p.save(update_fields=["verification_status", "updated_at"])
    assert admin_client.post(reverse("admin-job-approve", args=[p_job["id"]]), {"reason": "OK"}).json()["status"] == JobStatus.PUBLISHED
    assert pending_client.post(reverse("employer-job-pause", args=[p_job["id"]])).json()["status"] == JobStatus.PAUSED

    org_p.verification_status = OrganizationVerificationStatus.REJECTED
    org_p.save(update_fields=["verification_status", "updated_at"])

    assert pending_client.patch(reverse("employer-job-detail", args=[p_job["id"]]), {"title": "Blocked"}, format="json").status_code == 400
    assert pending_client.post(reverse("employer-job-reopen", args=[p_job["id"]])).status_code == 400

    # 4. VERIFIED org retains permitted edit (stays PUBLISHED) and direct reopen (PAUSED -> PUBLISHED)
    v_job = verified_client.post(reverse("employer-job-list-create"), _valid_job_payload(base_marketplace_data), format="json").json()
    assert verified_client.post(reverse("employer-job-submit", args=[v_job["id"]])).json()["status"] == JobStatus.PUBLISHED
    v_edited = verified_client.patch(reverse("employer-job-detail", args=[v_job["id"]]), {"title": "Updated Verified Job"}, format="json")
    assert v_edited.status_code == 200
    assert v_edited.json()["status"] == JobStatus.PUBLISHED
    assert verified_client.post(reverse("employer-job-pause", args=[v_job["id"]])).json()["status"] == JobStatus.PAUSED
    assert verified_client.post(reverse("employer-job-reopen", args=[v_job["id"]])).json()["status"] == JobStatus.PUBLISHED


@pytest.mark.django_db
def test_trusted_proxy_view_dedupe_model_location_validation_and_org_rename_search_sync(
    base_marketplace_data,
    settings,
) -> None:
    _u, _org, client = _make_employer("rename.org@example.com", "Old Everest Corp")
    job = client.post(reverse("employer-job-list-create"), _valid_job_payload(base_marketplace_data), format="json").json()
    assert client.post(reverse("employer-job-submit", args=[job["id"]])).json()["status"] == JobStatus.PUBLISHED

    # 1. Organization rename refreshes search vectors immediately
    rename_res = client.patch(reverse("employer-profile-me"), {"name": "Annapurna Quantum Labs"}, format="json")
    assert rename_res.status_code == 200
    anon = APIClient()
    search_new = anon.get(reverse("public-job-list"), {"q": "Annapurna Quantum"})
    assert search_new.status_code == 200
    assert search_new.json()["count"] == 1
    assert search_new.json()["results"][0]["id"] == job["id"]

    # 2. Trusted-proxy-aware view deduplication:
    # With NUM_PROXIES=0 (default), spoofed X-Forwarded-For MUST be ignored (same REMOTE_ADDR -> count stays 1)
    detail_url = reverse("public-job-detail", args=[job["slug"]])
    r1 = anon.get(detail_url, REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.10")
    r2 = anon.get(detail_url, REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.20")
    assert r1.json()["views_count"] == 1
    assert r2.json()["views_count"] == 1

    # With NUM_PROXIES=1, distinct client IPs behind trusted proxy increment views_count properly
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
    r3 = anon.get(detail_url, REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.30")
    r4 = anon.get(detail_url, REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.40")
    assert r3.json()["views_count"] == 2
    assert r4.json()["views_count"] == 3

    # 3. Model-level JobPosting.full_clean() rejects mismatched province/district/municipality
    bad_job = JobPosting(
        organization=_org,
        category=base_marketplace_data["category"],
        title="Bad Location Model",
        slug="bad-location-model",
        description="Long enough description for model clean check.",
        province=base_marketplace_data["bagmati"],
        district=base_marketplace_data["kaski"],  # Kaski belongs to Gandaki, not Bagmati
        municipality=base_marketplace_data["ktm_metro"],  # Kathmandu Metro belongs to Kathmandu
    )
    with pytest.raises(ValidationError):
        bad_job.full_clean()


@pytest.mark.django_db
def test_location_json_import_validation_and_job_throttles(base_marketplace_data, tmp_path, settings) -> None:
    # 1. Valid JSON location import
    valid_json = tmp_path / "valid_locations.json"
    valid_json.write_text(
        json.dumps(
            {
                "provinces": [
                    {
                        "code": 3,
                        "name": "Bagmati",
                        "districts": [
                            {
                                "name": "Kathmandu",
                                "municipalities": [
                                    {"name": "Kirtipur Municipality", "municipality_type": "MUNICIPALITY"},
                                ],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    call_command("seed_nepal_locations", file=str(valid_json))
    assert Municipality.objects.filter(slug="kirtipur-municipality").exists()

    # 2. Invalid municipality_type rejected safely
    bad_type_json = tmp_path / "bad_type.json"
    bad_type_json.write_text(
        json.dumps(
            {
                "provinces": [
                    {
                        "code": 3,
                        "name": "Bagmati",
                        "districts": [
                            {
                                "name": "Kathmandu",
                                "municipalities": [
                                    {"name": "Fake City", "municipality_type": "INVALID_TYPE"},
                                ],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CommandError):
        call_command("seed_nepal_locations", file=str(bad_type_json))

    # 3. Malformed JSON rejected safely
    malformed_json = tmp_path / "malformed.json"
    malformed_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(CommandError):
        call_command("seed_nepal_locations", file=str(malformed_json))

    # 4. Explicit 429 tests for PublicJobSearchThrottle & EmployerJobCreateThrottle
    anon = APIClient()
    search_statuses = [anon.get(reverse("public-job-list")).status_code for _ in range(62)]
    assert 200 in search_statuses
    assert 429 in search_statuses

    cache.clear()
    _u, _org, emp_client = _make_employer("throttle.jobs@example.com", "Throttle Jobs Corp")
    create_statuses = [
        emp_client.post(
            reverse("employer-job-list-create"),
            _valid_job_payload(base_marketplace_data, title=f"Throttled Job {i}"),
            format="json",
        ).status_code
        for i in range(22)
    ]
    assert 201 in create_statuses
    assert 429 in create_statuses


@pytest.mark.django_db
def test_public_salary_privacy_filters_and_sorting(base_marketplace_data) -> None:
    """HIDDEN and NEGOTIABLE salaries cannot be inferred via public salary filters or ordering."""
    _u, _org, client = _make_employer("salary.privacy@example.com", "Salary Privacy Corp")
    create_url = reverse("employer-job-list-create")
    list_url = reverse("public-job-list")

    def _create_and_publish(**overrides: object) -> dict:
        created = client.post(
            create_url,
            _valid_job_payload(base_marketplace_data, **overrides),
            format="json",
        )
        assert created.status_code == 201
        job_data = created.json()
        sub = client.post(reverse("employer-job-submit", args=[job_data["id"]]))
        assert sub.status_code == 200
        assert sub.json()["status"] == JobStatus.PUBLISHED
        return sub.json()

    now = timezone.now()

    show_low = _create_and_publish(
        title="Show Range Low",
        salary_visibility=SalaryVisibility.SHOW_RANGE,
        salary_min=60000,
        salary_max=90000,
    )
    show_high = _create_and_publish(
        title="Show Range High",
        salary_visibility=SalaryVisibility.SHOW_RANGE,
        salary_min=150000,
        salary_max=220000,
    )
    show_min_only = _create_and_publish(
        title="Show Range Min Only",
        salary_visibility=SalaryVisibility.SHOW_RANGE,
        salary_min=110000,
        salary_max=None,
    )
    show_max_only = _create_and_publish(
        title="Show Range Max Only",
        salary_visibility=SalaryVisibility.SHOW_RANGE,
        salary_min=None,
        salary_max=130000,
    )
    hidden_a = _create_and_publish(
        title="Hidden Salary Alpha",
        salary_visibility=SalaryVisibility.HIDDEN,
        salary_min=500000,
        salary_max=700000,
    )
    hidden_b = _create_and_publish(
        title="Hidden Salary Beta",
        salary_visibility=SalaryVisibility.HIDDEN,
        salary_min=30000,
        salary_max=40000,
    )
    negotiable = _create_and_publish(
        title="Negotiable Salary Role",
        salary_visibility=SalaryVisibility.NEGOTIABLE,
        salary_min=250000,
        salary_max=350000,
    )

    # Set distinct deterministic published_at timestamps so tie-breaking is unambiguous.
    JobPosting.objects.filter(id=hidden_a["id"]).update(published_at=now - timedelta(minutes=10))
    JobPosting.objects.filter(id=hidden_b["id"]).update(published_at=now - timedelta(minutes=5))
    JobPosting.objects.filter(id=negotiable["id"]).update(published_at=now - timedelta(minutes=1))

    anon = APIClient()

    # 1-4. Salary filters exclude HIDDEN and NEGOTIABLE at all thresholds while matching SHOW_RANGE
    for threshold in (0, 35000, 100000, 400000):
        res_min = anon.get(list_url, {"salary_min": threshold})
        assert res_min.status_code == 200
        returned_ids = {item["id"] for item in res_min.json()["results"]}
        assert hidden_a["id"] not in returned_ids
        assert hidden_b["id"] not in returned_ids
        assert negotiable["id"] not in returned_ids

        res_max = anon.get(list_url, {"salary_max": threshold + 1000000})
        assert res_max.status_code == 200
        returned_ids_max = {item["id"] for item in res_max.json()["results"]}
        assert hidden_a["id"] not in returned_ids_max
        assert hidden_b["id"] not in returned_ids_max
        assert negotiable["id"] not in returned_ids_max

    # SHOW_RANGE filters work accurately including partial min-only / max-only bounds
    mid_filter = anon.get(list_url, {"salary_min": 100000, "salary_max": 140000})
    assert mid_filter.status_code == 200
    assert {item["id"] for item in mid_filter.json()["results"]} == {
        show_min_only["id"],
        show_max_only["id"],
    }

    # Public API response still nulls out salary_min/max for HIDDEN and NEGOTIABLE
    all_res = anon.get(list_url)
    assert all_res.status_code == 200
    by_id = {item["id"]: item for item in all_res.json()["results"]}
    for non_public_id in (hidden_a["id"], hidden_b["id"], negotiable["id"]):
        assert by_id[non_public_id]["salary_min"] is None
        assert by_id[non_public_id]["salary_max"] is None
    assert by_id[show_high["id"]]["salary_min"] == 150000
    assert by_id[show_high["id"]]["salary_max"] == 220000

    # 5-7. Salary sorting places SHOW_RANGE first and non-public-salary jobs strictly last
    non_public_expected_tail = [negotiable["id"], hidden_b["id"], hidden_a["id"]]

    desc_res = anon.get(list_url, {"ordering": "salary_desc"})
    assert desc_res.status_code == 200
    desc_ids = [item["id"] for item in desc_res.json()["results"]]
    assert desc_ids[:4] == [
        show_high["id"],
        show_max_only["id"],
        show_min_only["id"],
        show_low["id"],
    ]
    assert desc_ids[4:] == non_public_expected_tail

    asc_res = anon.get(list_url, {"ordering": "salary_asc"})
    assert asc_res.status_code == 200
    asc_ids = [item["id"] for item in asc_res.json()["results"]]
    assert asc_ids[:4] == [
        show_low["id"],
        show_min_only["id"],
        show_max_only["id"],
        show_high["id"],
    ]
    assert asc_ids[4:] == non_public_expected_tail

    # 8. Mutating hidden salary values cannot alter relative order among hidden/negotiable jobs
    JobPosting.objects.filter(id=hidden_a["id"]).update(salary_min=1, salary_max=2)
    JobPosting.objects.filter(id=hidden_b["id"]).update(salary_min=900000, salary_max=999999)

    desc_after = [item["id"] for item in anon.get(list_url, {"ordering": "salary_desc"}).json()["results"]]
    asc_after = [item["id"] for item in anon.get(list_url, {"ordering": "salary_asc"}).json()["results"]]
    assert desc_after[4:] == non_public_expected_tail
    assert asc_after[4:] == non_public_expected_tail


@pytest.mark.django_db
def test_public_search_integer_bound_and_invalid_inputs(base_marketplace_data) -> None:
    """542-LOW-1: Extreme/invalid numeric params never trigger PostgreSQL DataError."""
    from apps.jobs.search import MAX_POSITIVE_INT, _parse_positive_int

    # Direct parser boundary assertions
    assert _parse_positive_int("100000") == 100000
    assert _parse_positive_int("0") == 0
    assert _parse_positive_int("-1") is None
    assert _parse_positive_int("-999999") is None
    assert _parse_positive_int("abc") is None
    assert _parse_positive_int("   ") is None
    assert _parse_positive_int(str(MAX_POSITIVE_INT)) == MAX_POSITIVE_INT
    assert _parse_positive_int(str(MAX_POSITIVE_INT + 1)) is None
    assert _parse_positive_int("999999999999999999999999999999") is None

    # End-to-end API behavior against real PostgreSQL
    _u, _org, client = _make_employer("bounds.org@example.com", "Bounds Org")
    created = client.post(
        reverse("employer-job-list-create"),
        _valid_job_payload(
            base_marketplace_data,
            title="Bounded Salary Job",
            salary_visibility=SalaryVisibility.SHOW_RANGE,
            salary_min=100000,
            salary_max=150000,
        ),
        format="json",
    ).json()
    assert client.post(reverse("employer-job-submit", args=[created["id"]])).status_code == 200

    anon = APIClient()
    list_url = reverse("public-job-list")

    # Valid positive integer filters work as expected
    valid_res = anon.get(list_url, {"salary_min": "100000", "salary_max": "160000"})
    assert valid_res.status_code == 200
    assert valid_res.json()["count"] == 1

    # Boundary value (MAX_POSITIVE_INT) executes cleanly on PostgreSQL and returns 0 matches
    boundary_res = anon.get(list_url, {"salary_min": str(MAX_POSITIVE_INT)})
    assert boundary_res.status_code == 200
    assert boundary_res.json()["count"] == 0

    # Above-boundary, extreme, negative, and non-numeric values are ignored safely (no 500 DataError)
    for bad_params in (
        {"salary_min": str(MAX_POSITIVE_INT + 1)},
        {"salary_max": "999999999999999999999999999999"},
        {"salary_min": "-500"},
        {"salary_min": "not-a-number"},
        {"posted_within": "999999999999999999999999999999"},
    ):
        res = anon.get(list_url, bad_params)
        assert res.status_code == 200
        assert res.json()["count"] == 1


# ---------------------------------------------------------------------------
# Phase 7.1.4.2 — Canonical Skill Resolver, Admin & PostgreSQL Concurrency Tests
# ---------------------------------------------------------------------------
from apps.jobs.models import Skill


def _count_canonical_skill(name: str) -> int:
    from django.db.models import Value
    from django.db.models.functions import Lower

    return (
        Skill.objects.annotate(_name_lower=Lower("name"))
        .filter(_name_lower=Lower(Value(name)))
        .count()
    )


def _get_canonical_skill(name: str) -> Skill:
    from django.db.models import Value
    from django.db.models.functions import Lower

    return (
        Skill.objects.annotate(_name_lower=Lower("name"))
        .filter(_name_lower=Lower(Value(name)))
        .get()
    )


def _make_admin_request(user: User):
    from django.contrib.messages.storage.fallback import FallbackStorage
    from django.test import RequestFactory

    rf = RequestFactory()
    req = rf.post("/admin/jobs/skill/")
    req.user = user
    req.session = {}
    req._messages = FallbackStorage(req)
    return req


@pytest.mark.django_db
def test_canonical_skill_symbol_names_slug_collision_and_legacy_reuse(base_marketplace_data):
    from apps.jobs.models import SkillOrigin
    from apps.jobs.services import (
        approve_skill_suggestion,
        create_job_draft,
        resolve_or_create_canonical_skill,
    )

    emp_user, org, _client = _make_employer("skills.emp@example.com", "Skills Emp Org")
    cat = base_marketplace_data["category"]
    superadmin = User.objects.create_superuser(
        email="sa.skills@example.com",
        password="SuperPassword!123",
        full_name="SA Skills",
    )

    # Pre-existing legacy skill with old naive slug
    legacy = Skill.objects.create(
        name="LegacyC++",
        slug="legacyc",
        origin=SkillOrigin.LEGACY_UNREVIEWED,
        is_candidate_selectable=False,
    )
    # Pre-existing skill occupying the generated slug of C++
    occupied = Skill.objects.create(
        name="C-Plus-Plus",
        slug="c-plus-plus",
        origin=SkillOrigin.ADMIN_CURATED,
        is_candidate_selectable=True,
    )

    job = create_job_draft(
        organization=org,
        actor=emp_user,
        data={
            "title": "Systems Engineer",
            "description": "Build high-performance services using C, C++, C#, .NET, and LegacyC++.",
            "category": cat,
            "workplace_type": WorkplaceType.REMOTE,
        },
        skill_names=["C", "C++", "C#", ".NET", "Node.js", "R&D", "CI/CD", "  c++  ", "legacyc++"],
    )

    attached_names = set(job.skills.values_list("name", flat=True))
    assert attached_names == {"C", "C++", "C#", ".NET", "Node.js", "R&D", "CI/CD", "LegacyC++"}

    # All newly employer-created skills are EMPLOYER_AUTO and NOT candidate-selectable
    cpp = _get_canonical_skill("C++")
    assert cpp.origin == SkillOrigin.EMPLOYER_AUTO
    assert cpp.is_candidate_selectable is False
    assert cpp.slug.startswith("c-plus-plus-") and cpp.slug != occupied.slug
    assert _get_canonical_skill("C#").slug == "c-sharp"
    assert _get_canonical_skill(".NET").slug == "dot-net"
    assert _get_canonical_skill("Node.js").slug == "node-dot-js"

    # Legacy skill reused by Lower("name") preserving id, slug, and origin
    legacy_after = _get_canonical_skill("LegacyC++")
    assert legacy_after.pk == legacy.pk
    assert legacy_after.slug == "legacyc"
    assert legacy_after.origin == SkillOrigin.LEGACY_UNREVIEWED
    assert legacy_after.is_candidate_selectable is False

    # Suggestion approval promotes existing EMPLOYER_AUTO skill without changing id/slug/origin
    from apps.candidates.models import CandidateSkill
    from apps.jobs.models import SkillSuggestion

    seeker = User.objects.create_user(
        email="s.cpp@example.com",
        password="StrongPassword!123",
        full_name="Seeker CPP",
        role=UserRole.JOB_SEEKER,
    )
    sugg = SkillSuggestion.objects.create(
        submitted_by=seeker,
        proposed_name="c++",
        normalized_name="c++",
    )
    approved_skill, count = approve_skill_suggestion(sugg.pk, reviewer=superadmin)
    assert count == 1
    assert approved_skill.pk == cpp.pk
    assert approved_skill.slug == cpp.slug
    assert approved_skill.origin == SkillOrigin.EMPLOYER_AUTO
    assert approved_skill.is_candidate_selectable is True
    assert CandidateSkill.objects.count() == 0

    # Approval of brand-new skill followed by employer job post preserves SUGGESTION_APPROVED & True
    sugg_new = SkillSuggestion.objects.create(
        submitted_by=seeker,
        proposed_name="GoLang",
        normalized_name="golang",
    )
    go_skill, _ = approve_skill_suggestion(sugg_new.pk, reviewer=superadmin)
    assert go_skill.origin == SkillOrigin.SUGGESTION_APPROVED
    assert go_skill.is_candidate_selectable is True
    job2 = create_job_draft(
        organization=org,
        actor=emp_user,
        data={
            "title": "Go Engineer",
            "description": "Write GoLang backend services for GANTAV marketplace.",
            "category": cat,
            "workplace_type": WorkplaceType.REMOTE,
        },
        skill_names=["  golang "],
    )
    assert list(job2.skills.values_list("pk", flat=True)) == [go_skill.pk]
    go_skill.refresh_from_db()
    assert go_skill.origin == SkillOrigin.SUGGESTION_APPROVED
    assert go_skill.is_candidate_selectable is True


@pytest.mark.django_db
def test_django_admin_skill_and_suggestion_rbac_creation_edit_and_bulk():
    from django.contrib.admin.sites import AdminSite

    from apps.accounts.models import AccountStatus
    from apps.jobs.admin import SkillAdmin, SkillAdminForm, SkillSuggestionAdmin
    from apps.jobs.models import SkillOrigin, SkillSuggestion, SkillSuggestionStatus

    site = AdminSite()
    skill_admin = SkillAdmin(Skill, site)
    sugg_admin = SkillSuggestionAdmin(SkillSuggestion, site)

    superadmin = User.objects.create_superuser(
        email="sa.admin@example.com",
        password="SuperPassword!123",
        full_name="SA Admin",
    )
    ordinary_staff = User.objects.create_user(
        email="staff.only@example.com",
        password="StrongPassword!123",
        full_name="Staff Only",
        role=UserRole.EMPLOYER,
        is_staff=True,
        is_superuser=False,
        account_status=AccountStatus.ACTIVE,
    )
    underpriv_sa = User.objects.create_user(
        email="sa.nostaff@example.com",
        password="StrongPassword!123",
        full_name="SA NoStaff",
        role=UserRole.SUPERADMIN,
        is_staff=False,
        is_superuser=True,
        account_status=AccountStatus.ACTIVE,
    )
    suspended_sa = User.objects.create_superuser(
        email="sa.susp@example.com",
        password="SuperPassword!123",
        full_name="SA Susp",
    )
    suspended_sa.account_status = AccountStatus.SUSPENDED
    suspended_sa.save()

    # RBAC checks
    assert skill_admin.has_module_permission(_make_admin_request(superadmin)) is True
    assert sugg_admin.has_module_permission(_make_admin_request(superadmin)) is True
    for denied in (ordinary_staff, underpriv_sa, suspended_sa):
        req = _make_admin_request(denied)
        assert skill_admin.has_module_permission(req) is False
        assert skill_admin.has_change_permission(req) is False
        assert sugg_admin.has_module_permission(req) is False
        assert sugg_admin.has_change_permission(req) is False

    # delete_selected disabled & has_delete_permission False
    sa_req = _make_admin_request(superadmin)
    assert skill_admin.has_delete_permission(sa_req) is False
    assert "delete_selected" not in skill_admin.get_actions(sa_req)
    assert sugg_admin.has_add_permission(sa_req) is False
    assert "delete_selected" not in sugg_admin.get_actions(sa_req)

    # Admin creation through SkillAdminForm + save_model -> canonical resolver
    form = SkillAdminForm(data={"name": "  C#  ", "is_candidate_selectable": True})
    assert form.is_valid(), form.errors
    obj = form.save(commit=False)
    skill_admin.save_model(sa_req, obj, form, change=False)
    assert obj.origin == SkillOrigin.ADMIN_CURATED
    assert obj.slug == "c-sharp"
    assert obj.is_candidate_selectable is True
    orig_id = obj.pk

    # Duplicate-name form validation produces clean ValidationError
    dup_form = SkillAdminForm(data={"name": "c#", "is_candidate_selectable": True})
    assert not dup_form.is_valid()
    assert "name" in dup_form.errors

    # Admin edit preserves id, slug, and origin
    edit_form = SkillAdminForm(data={"name": "C-Sharp", "is_candidate_selectable": False}, instance=obj)
    assert edit_form.is_valid(), edit_form.errors
    edited = edit_form.save(commit=False)
    skill_admin.save_model(sa_req, edited, edit_form, change=True)
    obj.refresh_from_db()
    assert obj.pk == orig_id
    assert obj.slug == "c-sharp"
    assert obj.origin == SkillOrigin.ADMIN_CURATED
    assert obj.name == "C-Sharp"
    assert obj.is_candidate_selectable is False

    # Bulk approve & revoke actions
    skill_admin.approve_skills_for_candidates(sa_req, Skill.objects.filter(pk=orig_id))
    obj.refresh_from_db()
    assert obj.is_candidate_selectable is True
    assert obj.origin == SkillOrigin.ADMIN_CURATED

    skill_admin.revoke_skills_for_candidates(sa_req, Skill.objects.filter(pk=orig_id))
    obj.refresh_from_db()
    assert obj.is_candidate_selectable is False

    # Suggestion admin moderation actions
    seeker = User.objects.create_user(
        email="sugg.adm@example.com",
        password="StrongPassword!123",
        full_name="Sugg Seeker",
        role=UserRole.JOB_SEEKER,
    )
    s1 = SkillSuggestion.objects.create(submitted_by=seeker, proposed_name="Zig", normalized_name="zig")
    s2 = SkillSuggestion.objects.create(submitted_by=seeker, proposed_name="SpamSkill", normalized_name="spamskill")
    sugg_admin.approve_selected_suggestions(sa_req, SkillSuggestion.objects.filter(pk=s1.pk))
    sugg_admin.reject_selected_suggestions(sa_req, SkillSuggestion.objects.filter(pk=s2.pk))
    s1.refresh_from_db()
    s2.refresh_from_db()
    assert s1.status == SkillSuggestionStatus.APPROVED
    assert s1.reviewed_by_id == superadmin.pk
    assert s1.approved_skill is not None and s1.approved_skill.is_candidate_selectable is True
    assert s2.status == SkillSuggestionStatus.REJECTED
    assert s2.reviewed_by_id == superadmin.pk
    assert bool(s2.rejection_reason)


def _setup_concurrency_marketplace():
    emp_user, org, _ = _make_employer("conc.emp@example.com", "Conc Emp Org")
    cat = JobCategory.objects.create(name="Software", slug="software-conc")
    superadmin = User.objects.create_superuser(
        email="sa.conc@example.com",
        password="SuperPassword!123",
        full_name="SA Conc",
    )
    return emp_user, org, cat, superadmin


@pytest.mark.django_db(transaction=True)
def test_concurrency_1_admin_rename_vs_employer_resolution_both_orders():
    import threading

    from django.db import close_old_connections, connection, transaction

    from apps.jobs.models import SkillOrigin
    from apps.jobs.services import create_job_draft, update_canonical_skill

    emp_user, org, cat, _sa = _setup_concurrency_marketplace()

    # --- Order A: Employer resolves "Node.js" BEFORE admin rename commits ---
    s1 = Skill.objects.create(
        name="Node.js",
        slug="node-dot-js",
        origin=SkillOrigin.ADMIN_CURATED,
        is_candidate_selectable=True,
    )
    job0 = create_job_draft(
        organization=org,
        actor=emp_user,
        data={
            "title": "Existing Node Job",
            "description": "Existing job referencing Node.js before rename.",
            "category": cat,
            "workplace_type": WorkplaceType.REMOTE,
        },
        skill_names=["Node.js"],
    )

    admin_ready = threading.Event()
    emp_done = threading.Event()
    errors: list[Exception] = []
    emp_job_ids: list[object] = []

    def admin_order_a():
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            with transaction.atomic():
                update_canonical_skill(skill_id=s1.pk, name="NodeJS", is_candidate_selectable=True)
                admin_ready.set()
                assert emp_done.wait(timeout=10)
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()

    def emp_order_a():
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            assert admin_ready.wait(timeout=10)
            j = create_job_draft(
                organization=org,
                actor=emp_user,
                data={
                    "title": "Concurrent Node Job A",
                    "description": "Employer resolves Node.js before admin commits rename.",
                    "category": cat,
                    "workplace_type": WorkplaceType.REMOTE,
                },
                skill_names=["Node.js"],
            )
            emp_job_ids.append(j.pk)
        except Exception as exc:
            errors.append(exc)
        finally:
            emp_done.set()
            connection.close()

    t1 = threading.Thread(target=admin_order_a)
    t2 = threading.Thread(target=emp_order_a)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not errors
    assert _count_canonical_skill("NodeJS") == 1
    assert _count_canonical_skill("Node.js") == 0
    s1.refresh_from_db()
    assert s1.name == "NodeJS"
    assert s1.slug == "node-dot-js"
    assert s1.origin == SkillOrigin.ADMIN_CURATED
    assert list(job0.skills.values_list("pk", flat=True)) == [s1.pk]
    job_a = JobPosting.objects.get(pk=emp_job_ids[0])
    assert list(job_a.skills.values_list("pk", flat=True)) == [s1.pk]
    assert job_a.status_history.count() == 1

    # --- Order B: Admin commits rename BEFORE employer resolves "Node.js" ---
    # s1 is now committed as "NodeJS" (slug="node-dot-js"); employer posts "Node.js"
    job_b = create_job_draft(
        organization=org,
        actor=emp_user,
        data={
            "title": "Post-Rename Node Job B",
            "description": "Employer resolves Node.js after rename committed.",
            "category": cat,
            "workplace_type": WorkplaceType.REMOTE,
        },
        skill_names=["Node.js"],
    )
    assert _count_canonical_skill("NodeJS") == 1
    assert _count_canonical_skill("Node.js") == 1
    s2 = _get_canonical_skill("Node.js")
    assert s2.pk != s1.pk
    assert s2.slug.startswith("node-dot-js-")
    assert s2.origin == SkillOrigin.EMPLOYER_AUTO
    assert s2.is_candidate_selectable is False
    assert list(job0.skills.values_list("pk", flat=True)) == [s1.pk]
    assert list(job_b.skills.values_list("pk", flat=True)) == [s2.pk]


@pytest.mark.django_db(transaction=True)
def test_concurrency_2_admin_rename_vs_new_name_creation_race():
    import threading

    from django.db import close_old_connections, connection

    from apps.jobs.models import SkillOrigin
    from apps.jobs.services import JobDomainError, create_job_draft, update_canonical_skill

    emp_user, org, cat, _sa = _setup_concurrency_marketplace()
    s1 = Skill.objects.create(
        name="Vue.js",
        slug="vue-dot-js",
        origin=SkillOrigin.ADMIN_CURATED,
        is_candidate_selectable=True,
    )

    barrier = threading.Barrier(2, timeout=10)
    outcomes: dict[str, str] = {}
    unexpected: list[Exception] = []

    def admin_worker():
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier.wait()
            try:
                update_canonical_skill(skill_id=s1.pk, name="VueJS", is_candidate_selectable=True)
                outcomes["admin"] = "renamed"
            except JobDomainError:
                outcomes["admin"] = "domain_conflict"
        except Exception as exc:
            unexpected.append(exc)
        finally:
            connection.close()

    def emp_worker():
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier.wait()
            j = create_job_draft(
                organization=org,
                actor=emp_user,
                data={
                    "title": "VueJS Job",
                    "description": "Employer concurrently creates VueJS skill.",
                    "category": cat,
                    "workplace_type": WorkplaceType.REMOTE,
                },
                skill_names=["VueJS"],
            )
            outcomes["emp"] = f"job:{j.pk}"
        except Exception as exc:
            unexpected.append(exc)
        finally:
            connection.close()

    t1 = threading.Thread(target=admin_worker)
    t2 = threading.Thread(target=emp_worker)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not unexpected
    assert outcomes["admin"] in ("renamed", "domain_conflict")
    assert outcomes["emp"].startswith("job:")
    assert _count_canonical_skill("VueJS") == 1


@pytest.mark.django_db(transaction=True)
def test_concurrency_3_opposite_order_bulk_selectability():
    import threading

    from django.db import close_old_connections, connection

    from apps.jobs.models import SkillOrigin
    from apps.jobs.services import set_skills_candidate_selectability

    skills = [
        Skill.objects.create(
            name=f"BulkSkill{i}",
            slug=f"bulk-skill-{i}",
            origin=SkillOrigin.ADMIN_CURATED,
            is_candidate_selectable=False,
        )
        for i in range(3)
    ]
    ids_fwd = [s.pk for s in skills]
    ids_rev = list(reversed(ids_fwd))

    barrier = threading.Barrier(2, timeout=10)
    errors: list[Exception] = []

    def worker(ids, flag):
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier.wait()
            set_skills_candidate_selectability(skill_ids=ids, selectable=flag)
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()

    t1 = threading.Thread(target=worker, args=(ids_fwd, True))
    t2 = threading.Thread(target=worker, args=(ids_rev, False))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not errors
    refreshed = list(Skill.objects.filter(pk__in=ids_fwd).order_by("name"))
    flags = {s.is_candidate_selectable for s in refreshed}
    assert len(flags) == 1  # Atomic uniform state (all True or all False)
    for idx, s in enumerate(refreshed):
        assert s.origin == SkillOrigin.ADMIN_CURATED
        assert s.slug == f"bulk-skill-{idx}"


@pytest.mark.django_db(transaction=True)
def test_concurrency_4_bulk_revocation_vs_employer_job_creation():
    import threading

    from django.db import close_old_connections, connection

    from apps.jobs.models import SkillOrigin
    from apps.jobs.services import create_job_draft, set_skills_candidate_selectability

    emp_user, org, cat, _sa = _setup_concurrency_marketplace()
    py = Skill.objects.create(
        name="Python",
        slug="python",
        origin=SkillOrigin.ADMIN_CURATED,
        is_candidate_selectable=True,
    )

    barrier = threading.Barrier(2, timeout=10)
    errors: list[Exception] = []
    job_ids: list[object] = []

    def revoke_worker():
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier.wait()
            set_skills_candidate_selectability(skill_ids=[py.pk], selectable=False)
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()

    def emp_worker():
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier.wait()
            j = create_job_draft(
                organization=org,
                actor=emp_user,
                data={
                    "title": "Python Job",
                    "description": "Employer uses Python concurrently with revocation.",
                    "category": cat,
                    "workplace_type": WorkplaceType.REMOTE,
                },
                skill_names=["Python"],
            )
            job_ids.append(j.pk)
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()

    t1 = threading.Thread(target=revoke_worker)
    t2 = threading.Thread(target=emp_worker)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not errors
    py.refresh_from_db()
    assert py.is_candidate_selectable is False
    assert py.origin == SkillOrigin.ADMIN_CURATED
    job = JobPosting.objects.get(pk=job_ids[0])
    assert list(job.skills.values_list("pk", flat=True)) == [py.pk]


@pytest.mark.django_db(transaction=True)
def test_concurrency_5_bulk_approval_vs_suggestion_approval_and_multi_skill_races():
    import threading

    from django.db import close_old_connections, connection

    from apps.candidates.models import CandidateSkill
    from apps.jobs.models import SkillOrigin, SkillSuggestion, SkillSuggestionStatus
    from apps.jobs.services import (
        JobTransitionError,
        approve_skill_suggestion,
        create_job_draft,
        set_skills_candidate_selectability,
    )

    emp_user, org, cat, superadmin = _setup_concurrency_marketplace()
    rust = Skill.objects.create(
        name="Rust",
        slug="rust",
        origin=SkillOrigin.EMPLOYER_AUTO,
        is_candidate_selectable=False,
    )
    seeker1 = User.objects.create_user(
        email="s1.conc@example.com",
        password="StrongPassword!123",
        full_name="S1",
        role=UserRole.JOB_SEEKER,
    )
    seeker2 = User.objects.create_user(
        email="s2.conc@example.com",
        password="StrongPassword!123",
        full_name="S2",
        role=UserRole.JOB_SEEKER,
    )
    sugg = SkillSuggestion.objects.create(submitted_by=seeker1, proposed_name="rust", normalized_name="rust")

    barrier = threading.Barrier(2, timeout=10)
    errors: list[Exception] = []

    def bulk_worker():
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier.wait()
            set_skills_candidate_selectability(skill_ids=[rust.pk], selectable=True)
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()

    def sugg_worker():
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier.wait()
            approve_skill_suggestion(sugg.pk, reviewer=superadmin)
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()

    t1 = threading.Thread(target=bulk_worker)
    t2 = threading.Thread(target=sugg_worker)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not errors
    assert _count_canonical_skill("Rust") == 1
    rust.refresh_from_db()
    sugg.refresh_from_db()
    assert rust.is_candidate_selectable is True
    assert rust.origin == SkillOrigin.EMPLOYER_AUTO
    assert sugg.status == SkillSuggestionStatus.APPROVED
    assert sugg.approved_skill_id == rust.pk
    assert CandidateSkill.objects.count() == 0

    # Opposite-order multi-skill employer creation + two admins approving equivalent suggestions
    s_a = SkillSuggestion.objects.create(submitted_by=seeker1, proposed_name="C++", normalized_name="c++")
    s_b = SkillSuggestion.objects.create(submitted_by=seeker2, proposed_name=" c++ ", normalized_name="c++")
    barrier2 = threading.Barrier(4, timeout=10)
    errors2: list[Exception] = []
    admin_results: list[str] = []
    lk = threading.Lock()

    def emp_multi(skill_list, suffix):
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier2.wait()
            create_job_draft(
                organization=org,
                actor=emp_user,
                data={
                    "title": f"Multi Skill {suffix}",
                    "description": "Testing opposite-order multi-skill concurrent creation.",
                    "category": cat,
                    "workplace_type": WorkplaceType.REMOTE,
                },
                skill_names=skill_list,
            )
        except Exception as exc:
            errors2.append(exc)
        finally:
            connection.close()

    def adm_approve(sid):
        close_old_connections()
        try:
            with connection.cursor() as cur:
                cur.execute("SET lock_timeout = '5s'; SET statement_timeout = '10s';")
            barrier2.wait()
            try:
                approve_skill_suggestion(sid, reviewer=superadmin)
                res = "approved"
            except JobTransitionError:
                res = "already_approved"
            with lk:
                admin_results.append(res)
        except Exception as exc:
            errors2.append(exc)
        finally:
            connection.close()

    threads = [
        threading.Thread(target=emp_multi, args=(["C++", "C#", ".NET"], "1")),
        threading.Thread(target=emp_multi, args=([".NET", "C#", "C++"], "2")),
        threading.Thread(target=adm_approve, args=(s_a.pk,)),
        threading.Thread(target=adm_approve, args=(s_b.pk,)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert not errors2
    assert sorted(admin_results) == ["already_approved", "approved"]
    assert _count_canonical_skill("C++") == 1
    assert _count_canonical_skill("C#") == 1
    assert _count_canonical_skill(".NET") == 1
    assert _get_canonical_skill("C++").is_candidate_selectable is True
    assert _get_canonical_skill("C#").is_candidate_selectable is False
    assert _get_canonical_skill(".NET").is_candidate_selectable is False
    s_a.refresh_from_db()
    s_b.refresh_from_db()
    assert s_a.status == SkillSuggestionStatus.APPROVED
    assert s_b.status == SkillSuggestionStatus.APPROVED
    assert CandidateSkill.objects.count() == 0


@pytest.mark.django_db
def test_django_admin_concurrent_skill_rename_conflict_handled_gracefully(monkeypatch, base_marketplace_data):
    """FINDING-7143-01 regression: concurrent rename conflict returns admin error, not HTTP 500."""
    from django.contrib.admin.models import LogEntry
    from django.contrib.messages import constants as msg_levels
    from django.test import Client

    from apps.jobs.admin import SkillAdminForm
    from apps.jobs.models import SkillOrigin
    from apps.jobs.services import create_job_draft

    emp_user, org, _ = _make_employer("adm.race.emp@example.com", "Adm Race Org")
    cat = base_marketplace_data["category"]
    superadmin = User.objects.create_superuser(
        email="sa.race.adm@example.com",
        password="SuperPassword!123",
        full_name="SA Race Admin",
    )
    skill = Skill.objects.create(
        name="Node.js",
        slug="node-dot-js",
        origin=SkillOrigin.ADMIN_CURATED,
        is_candidate_selectable=True,
    )
    job = create_job_draft(
        organization=org,
        actor=emp_user,
        data={
            "title": "Admin Race Job",
            "description": "Verifies job link survives failed concurrent admin rename.",
            "category": cat,
            "workplace_type": WorkplaceType.REMOTE,
        },
        skill_names=["Node.js"],
    )

    client = Client()
    assert client.login(email=superadmin.email, password="SuperPassword!123")
    change_url = f"/admin/jobs/skill/{skill.pk}/change/"

    # Deterministically simulate another writer inserting "NodeJS" right after form validation passes
    # (between form.is_valid() and save_model() -> update_canonical_skill()).
    from apps.jobs.admin import SkillAdmin

    orig_save_model = SkillAdmin.save_model
    injected = {"done": False}

    def save_model_with_concurrent_insert(self, request, obj, form, change):
        if change and not injected["done"]:
            injected["done"] = True
            Skill.objects.create(
                name="NodeJS",
                slug="nodejs",
                origin=SkillOrigin.EMPLOYER_AUTO,
                is_candidate_selectable=False,
            )
        return orig_save_model(self, request, obj, form, change)

    monkeypatch.setattr(SkillAdmin, "save_model", save_model_with_concurrent_insert)

    log_count_before = LogEntry.objects.count()
    resp = client.post(
        change_url,
        {"name": "NodeJS", "is_candidate_selectable": "on", "_save": "Save"},
    )

    assert resp.status_code == 302
    assert resp["Location"] == change_url
    msgs = list(resp.wsgi_request._messages)
    assert any(m.level == msg_levels.ERROR and "already exists" in str(m) for m in msgs)
    assert not any(m.level == msg_levels.SUCCESS for m in msgs)
    assert LogEntry.objects.count() == log_count_before

    # Original Skill and job relationship remain completely intact
    skill.refresh_from_db()
    assert skill.name == "Node.js"
    assert skill.slug == "node-dot-js"
    assert skill.origin == SkillOrigin.ADMIN_CURATED
    assert skill.is_candidate_selectable is True
    assert list(job.skills.values_list("pk", flat=True)) == [skill.pk]

    # Normal non-conflicting rename through Django Admin still succeeds cleanly
    monkeypatch.setattr(SkillAdmin, "save_model", orig_save_model)
    ok_resp = client.post(
        change_url,
        {"name": "Node.js Runtime", "is_candidate_selectable": "on", "_save": "Save"},
    )
    assert ok_resp.status_code == 302
    ok_msgs = list(ok_resp.wsgi_request._messages)
    assert any(m.level == msg_levels.SUCCESS for m in ok_msgs)
    skill.refresh_from_db()
    assert skill.name == "Node.js Runtime"
    assert skill.slug == "node-dot-js"
    assert skill.origin == SkillOrigin.ADMIN_CURATED
    assert list(job.skills.values_list("pk", flat=True)) == [skill.pk]





