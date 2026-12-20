"""Comprehensive Phase 6.2 tests for applications domain, constraints, state machine, consent, offers, and audit."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.contrib.admin.sites import AdminSite
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts.models import AccountStatus, User, UserRole
from apps.applications.admin import (
    ApplicationDocumentAdmin,
    ApplicationDocumentConsentAdmin,
    ApplicationInternalNoteAdmin,
    ApplicationStatusHistoryAdmin,
    JobApplicationAdmin,
)
from apps.applications.constants import (
    ApplicationStatus,
    ConsentEventType,
    InterviewMode,
    OfferStatus,
    OutboxEventType,
)
from apps.applications.models import (
    ApplicationDocument,
    ApplicationDocumentConsent,
    ApplicationInternalNote,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationOutboxEvent,
    ApplicationStatusHistory,
    JobApplication,
)
from apps.applications.permissions import verify_employer_cv_access_authorization
from apps.applications.services import (
    add_internal_note,
    anonymize_candidate_application_snapshots,
    create_offer_draft,
    issue_offer,
    list_internal_notes_for_employer,
    respond_to_offer,
    revoke_cv_consent,
    schedule_interview,
    submit_application,
    transition_application_status,
    withdraw_application,
    withdraw_offer,
)
from apps.applications.state_machine import (
    ApplicationEligibilityError,
    ApplicationPermissionError,
    ApplicationTransitionError,
    DocumentAuthorizationError,
    DuplicateApplicationError,
)
from apps.candidates.models import JobSeekerProfile
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.jobs.models import (
    JobCategory,
    JobPosting,
    JobStatus,
    SalaryPeriod,
    WorkplaceType,
)
from apps.storage.models import CandidateDocument, DocumentStatus, ScanStatus

STRONG_PASSWORD = "Gantav!AppTest2026"


def _make_seeker(
    email: str,
    full_name: str = "Sita Sharma",
    *,
    verified: bool = True,
    status: str = AccountStatus.ACTIVE,
) -> tuple[User, JobSeekerProfile]:
    user = User.objects.create_user(
        email=email,
        password=STRONG_PASSWORD,
        full_name=full_name,
        role=UserRole.JOB_SEEKER,
        account_status=status,
        is_email_verified=verified,
        email_verified_at=timezone.now() if verified else None,
    )
    profile = JobSeekerProfile.objects.create(
        user=user,
        full_name=full_name,
        headline="Backend Engineer",
        current_location="Kathmandu",
    )
    return user, profile


def _make_employer_user(
    email: str,
    org: EmployerOrganization,
    *,
    role: str = MembershipRole.OWNER,
    verified: bool = True,
    active_membership: bool = True,
) -> User:
    user = User.objects.create_user(
        email=email,
        password=STRONG_PASSWORD,
        full_name=f"{role.title()} User",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE if verified else AccountStatus.UNVERIFIED,
        is_email_verified=verified,
        email_verified_at=timezone.now() if verified else None,
    )
    EmployerMembership.objects.create(
        user=user,
        organization=org,
        role=role,
        is_active=active_membership,
    )
    return user


def _make_cv(
    profile: JobSeekerProfile,
    *,
    status: str = DocumentStatus.ACTIVE,
    scan_status: str = ScanStatus.CLEAN,
    filename: str = "resume.pdf",
) -> CandidateDocument:
    return CandidateDocument.objects.create(
        candidate_profile=profile,
        original_filename=filename,
        storage_key=f"docs/ab/{uuid.uuid4().hex}.pdf",
        storage_backend="local",
        file_extension="pdf",
        mime_type="application/pdf",
        file_size_bytes=2048,
        sha256_checksum=uuid.uuid4().hex + uuid.uuid4().hex,
        is_primary=(status == DocumentStatus.ACTIVE),
        status=status,
        scan_status=scan_status,
    )


@pytest.fixture
def domain_env(db):
    category = JobCategory.objects.create(
        name="Engineering",
        slug="engineering",
    )
    org_a = EmployerOrganization.objects.create(
        name="Himalaya Tech",
        slug="himalaya-tech",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    org_b = EmployerOrganization.objects.create(
        name="Everest Labs",
        slug="everest-labs",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    owner_a = _make_employer_user("owner-a@example.com", org_a, role=MembershipRole.OWNER)
    admin_a = _make_employer_user("admin-a@example.com", org_a, role=MembershipRole.ADMIN)
    recruiter_a = _make_employer_user("recruiter-a@example.com", org_a, role=MembershipRole.RECRUITER)
    viewer_a = _make_employer_user("viewer-a@example.com", org_a, role=MembershipRole.VIEWER)
    owner_b = _make_employer_user("owner-b@example.com", org_b, role=MembershipRole.OWNER)

    now = timezone.now()
    job_a = JobPosting.objects.create(
        organization=org_a,
        created_by=owner_a,
        updated_by=owner_a,
        title="Senior Django Engineer",
        slug=f"senior-django-{uuid.uuid4().hex[:6]}",
        description="Build Nepal's leading employment marketplace backend.",
        category=category,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=14),
        expires_at=now + timedelta(days=30),
    )
    job_a2 = JobPosting.objects.create(
        organization=org_a,
        created_by=owner_a,
        updated_by=owner_a,
        title="Frontend Next.js Engineer",
        slug=f"frontend-next-{uuid.uuid4().hex[:6]}",
        description="Build accessible Next.js interfaces for job seekers.",
        category=category,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=14),
        expires_at=now + timedelta(days=30),
    )

    seeker_1, profile_1 = _make_seeker("seeker1@example.com", "Sita Sharma")
    seeker_2, profile_2 = _make_seeker("seeker2@example.com", "Ram Thapa")
    cv_1 = _make_cv(profile_1, filename="sita-cv.pdf")
    cv_2 = _make_cv(profile_2, filename="ram-cv.pdf")

    return {
        "category": category,
        "org_a": org_a,
        "org_b": org_b,
        "owner_a": owner_a,
        "admin_a": admin_a,
        "recruiter_a": recruiter_a,
        "viewer_a": viewer_a,
        "owner_b": owner_b,
        "job_a": job_a,
        "job_a2": job_a2,
        "seeker_1": seeker_1,
        "profile_1": profile_1,
        "seeker_2": seeker_2,
        "profile_2": profile_2,
        "cv_1": cv_1,
        "cv_2": cv_2,
    }


# ---------------------------------------------------------------------------
# 1. Application Integrity & Eligibility
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_submit_application_enforces_uniqueness_and_prevents_reapply_after_withdrawal(domain_env):
    app = submit_application(
        candidate_user=domain_env["seeker_1"],
        job=domain_env["job_a"],
        document=domain_env["cv_1"],
        cv_consent_accepted=True,
        consent_text="I consent to sharing my CV for this job application.",
        cover_letter="Excited to apply.",
    )
    assert app.status == ApplicationStatus.SUBMITTED
    assert app.organization_id == domain_env["org_a"].id
    assert app.status_history.count() == 1
    assert ApplicationOutboxEvent.objects.filter(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    ).exists()

    # Duplicate submission rejected
    with pytest.raises(DuplicateApplicationError):
        submit_application(
            candidate_user=domain_env["seeker_1"],
            job=domain_env["job_a"],
        )

    # Withdraw application, then verify reapplication is still blocked (Approved Decision #3)
    withdraw_application(application=app, candidate_user=domain_env["seeker_1"], reason="Accepted another role")
    with pytest.raises(DuplicateApplicationError):
        submit_application(
            candidate_user=domain_env["seeker_1"],
            job=domain_env["job_a"],
        )

    # DB-level uniqueness constraint independently enforces this even bypassing service
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            JobApplication.objects.create(
                job=domain_env["job_a"],
                candidate_profile=domain_env["profile_1"],
            )


@pytest.mark.django_db
def test_idempotency_key_replays_safely_and_rejects_cross_job_reuse(domain_env):
    idem = uuid.uuid4()
    app1 = submit_application(
        candidate_user=domain_env["seeker_1"],
        job=domain_env["job_a"],
        idempotency_key=idem,
    )
    app2 = submit_application(
        candidate_user=domain_env["seeker_1"],
        job=domain_env["job_a"],
        idempotency_key=idem,
    )
    assert app1.id == app2.id

    with pytest.raises(ApplicationEligibilityError):
        submit_application(
            candidate_user=domain_env["seeker_1"],
            job=domain_env["job_a2"],
            idempotency_key=idem,
        )


@pytest.mark.django_db
def test_ineligible_jobs_and_candidates_are_rejected(domain_env):
    # Unverified seeker
    unverified_user, _ = _make_seeker("unverified@example.com", verified=False, status=AccountStatus.UNVERIFIED)
    with pytest.raises(ApplicationPermissionError):
        submit_application(candidate_user=unverified_user, job=domain_env["job_a"])

    # Employer cannot apply
    with pytest.raises(ApplicationPermissionError):
        submit_application(candidate_user=domain_env["owner_a"], job=domain_env["job_a"])

    # Closed / paused / expired job rejected
    job = domain_env["job_a"]
    job.status = JobStatus.CLOSED
    job.save(update_fields=["status"])
    with pytest.raises(ApplicationEligibilityError):
        submit_application(candidate_user=domain_env["seeker_1"], job=job)

    job.status = JobStatus.PUBLISHED
    job.application_deadline = timezone.now() - timedelta(minutes=5)
    job.save(update_fields=["status", "application_deadline"])
    with pytest.raises(ApplicationEligibilityError):
        submit_application(candidate_user=domain_env["seeker_1"], job=job)


# ---------------------------------------------------------------------------
# 2. State Machine & Concurrency Protection
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_full_valid_pipeline_transitions_and_history(domain_env):
    app = submit_application(candidate_user=domain_env["seeker_1"], job=domain_env["job_a"])

    app = transition_application_status(
        application=app, to_status=ApplicationStatus.UNDER_REVIEW, actor=domain_env["recruiter_a"]
    )
    app = transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=domain_env["recruiter_a"]
    )
    app = transition_application_status(
        application=app, to_status=ApplicationStatus.INTERVIEW, actor=domain_env["recruiter_a"]
    )
    # Recruiter cannot transition directly to OFFERED (OWNER/ADMIN only)
    with pytest.raises(ApplicationPermissionError):
        transition_application_status(
            application=app, to_status=ApplicationStatus.OFFERED, actor=domain_env["recruiter_a"]
        )

    app = transition_application_status(
        application=app, to_status=ApplicationStatus.OFFERED, actor=domain_env["admin_a"]
    )
    # Candidate cannot mark themselves HIRED
    with pytest.raises(ApplicationPermissionError):
        transition_application_status(
            application=app, to_status=ApplicationStatus.HIRED, actor=domain_env["seeker_1"]
        )

    app = transition_application_status(
        application=app, to_status=ApplicationStatus.HIRED, actor=domain_env["owner_a"]
    )
    assert app.status == ApplicationStatus.HIRED
    assert app.hired_at is not None
    # Initial SUBMITTED + 5 transitions = 6 history records
    assert app.status_history.count() == 6

    # HIRED is terminal
    with pytest.raises(ApplicationTransitionError):
        transition_application_status(
            application=app,
            to_status=ApplicationStatus.REJECTED,
            actor=domain_env["owner_a"],
            reason="Changed mind",
        )


@pytest.mark.django_db
def test_rejected_is_terminal_requires_reason_and_stale_transition_fails_safely(domain_env):
    app = submit_application(candidate_user=domain_env["seeker_1"], job=domain_env["job_a"])

    # Rejection without sufficient reason fails
    with pytest.raises(ApplicationTransitionError):
        transition_application_status(
            application=app,
            to_status=ApplicationStatus.REJECTED,
            actor=domain_env["recruiter_a"],
            reason="no",
        )

    # Stale expected_from_status fails without corrupting history
    with pytest.raises(ApplicationTransitionError):
        transition_application_status(
            application=app,
            to_status=ApplicationStatus.SHORTLISTED,
            actor=domain_env["recruiter_a"],
            expected_from_status=ApplicationStatus.UNDER_REVIEW,
        )
    assert app.status_history.count() == 1

    # Valid rejection
    app = transition_application_status(
        application=app,
        to_status=ApplicationStatus.REJECTED,
        actor=domain_env["recruiter_a"],
        reason="Lacks required Django production experience.",
    )
    assert app.status == ApplicationStatus.REJECTED
    assert app.rejected_at is not None

    # Cannot reopen REJECTED (Approved Decision #2)
    for target in (ApplicationStatus.UNDER_REVIEW, ApplicationStatus.SHORTLISTED, ApplicationStatus.SUBMITTED):
        with pytest.raises(ApplicationTransitionError):
            transition_application_status(
                application=app, to_status=target, actor=domain_env["owner_a"]
            )


# ---------------------------------------------------------------------------
# 3. CV Document Relationship, Consent & Independent Revocation
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_cv_ownership_clean_check_and_explicit_consent_enforced(domain_env):
    # Cross-candidate document rejected
    with pytest.raises(DocumentAuthorizationError):
        submit_application(
            candidate_user=domain_env["seeker_1"],
            job=domain_env["job_a"],
            document=domain_env["cv_2"],
            cv_consent_accepted=True,
        )

    # Missing explicit consent rejected
    with pytest.raises(DocumentAuthorizationError):
        submit_application(
            candidate_user=domain_env["seeker_1"],
            job=domain_env["job_a"],
            document=domain_env["cv_1"],
            cv_consent_accepted=False,
        )

    # Quarantined / unscanned CV rejected
    quarantined_cv = _make_cv(
        domain_env["profile_1"],
        status=DocumentStatus.QUARANTINED,
        scan_status=ScanStatus.PENDING,
        filename="pending.pdf",
    )
    with pytest.raises(DocumentAuthorizationError):
        submit_application(
            candidate_user=domain_env["seeker_1"],
            job=domain_env["job_a"],
            document=quarantined_cv,
            cv_consent_accepted=True,
        )


@pytest.mark.django_db
def test_independent_consent_revocation_and_7_gate_employer_cv_authorization(domain_env):
    app1 = submit_application(
        candidate_user=domain_env["seeker_1"],
        job=domain_env["job_a"],
        document=domain_env["cv_1"],
        cv_consent_accepted=True,
        consent_text="Consent v1.0",
    )
    # Second application by same candidate to same org WITHOUT CV consent
    app2 = submit_application(
        candidate_user=domain_env["seeker_1"],
        job=domain_env["job_a2"],
        document=None,
    )

    # OWNER, ADMIN, RECRUITER pass 7-gate authorization on app1
    for employer_user in (domain_env["owner_a"], domain_env["admin_a"], domain_env["recruiter_a"]):
        ctx = verify_employer_cv_access_authorization(user=employer_user, application=app1)
        assert ctx.document.id == domain_env["cv_1"].id

    # VIEWER is strictly denied CV access
    with pytest.raises(ApplicationPermissionError):
        verify_employer_cv_access_authorization(user=domain_env["viewer_a"], application=app1)

    # Cross-org employer is strictly denied CV access
    with pytest.raises(ApplicationPermissionError):
        verify_employer_cv_access_authorization(user=domain_env["owner_b"], application=app1)

    # Consent on app1 does NOT authorize CV access on app2
    with pytest.raises(DocumentAuthorizationError):
        verify_employer_cv_access_authorization(user=domain_env["owner_a"], application=app2)

    # Candidate revokes consent independently of withdrawing (Approved Decision #5)
    revocation = revoke_cv_consent(
        application=app1,
        candidate_user=domain_env["seeker_1"],
        reason="No longer wish to share CV file.",
    )
    assert revocation.event_type == ConsentEventType.REVOKED

    app1.refresh_from_db()
    # Application is preserved and NOT withdrawn
    assert app1.status == ApplicationStatus.SUBMITTED
    # Both GRANTED and REVOKED consent records are preserved
    assert app1.consent_events.filter(event_type=ConsentEventType.GRANTED).count() == 1
    assert app1.consent_events.filter(event_type=ConsentEventType.REVOKED).count() == 1
    # Underlying CandidateDocument is NOT deleted automatically
    domain_env["cv_1"].refresh_from_db()
    assert domain_env["cv_1"].status == DocumentStatus.ACTIVE

    # Future employer CV authorization is blocked immediately
    with pytest.raises(DocumentAuthorizationError):
        verify_employer_cv_access_authorization(user=domain_env["owner_a"], application=app1)


# ---------------------------------------------------------------------------
# 4. Distinct Offer Lifecycle & Permissions (Approved Decision #4)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_offer_permissions_and_distinct_decline_vs_withdrawal(domain_env):
    app = submit_application(candidate_user=domain_env["seeker_1"], job=domain_env["job_a"])
    app = transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=domain_env["recruiter_a"]
    )

    # RECRUITER and VIEWER cannot create offers
    for forbidden_user in (domain_env["recruiter_a"], domain_env["viewer_a"], domain_env["owner_b"]):
        with pytest.raises(ApplicationPermissionError):
            create_offer_draft(application=app, actor=forbidden_user, salary_amount=150000)

    # ADMIN creates draft; RECRUITER cannot issue it; OWNER issues it
    offer = create_offer_draft(
        application=app,
        actor=domain_env["admin_a"],
        salary_amount=180000,
        salary_period=SalaryPeriod.MONTHLY,
        terms_summary="Full-time remote engineering role.",
    )
    with pytest.raises(ApplicationPermissionError):
        issue_offer(offer=offer, actor=domain_env["recruiter_a"])

    offer = issue_offer(offer=offer, actor=domain_env["owner_a"])
    app.refresh_from_db()
    assert offer.status == OfferStatus.ISSUED
    assert app.status == ApplicationStatus.OFFERED

    # DB partial unique constraint prevents a second simultaneous ISSUED offer
    second_draft = create_offer_draft(application=app, actor=domain_env["owner_a"], salary_amount=200000)
    with pytest.raises(ApplicationTransitionError):
        issue_offer(offer=second_draft, actor=domain_env["owner_a"])

    # Candidate DECLINES offer -> OfferStatus=DECLINED, JobApplication stays OFFERED (NOT WITHDRAWN!)
    declined = respond_to_offer(
        offer=offer,
        candidate_user=domain_env["seeker_1"],
        accept=False,
        response_note="Compensation below expectation.",
    )
    app.refresh_from_db()
    assert declined.status == OfferStatus.DECLINED
    assert app.status == ApplicationStatus.OFFERED
    assert app.withdrawn_at is None

    # Terminal offer cannot be accepted after decline
    with pytest.raises(ApplicationTransitionError):
        respond_to_offer(offer=declined, candidate_user=domain_env["seeker_1"], accept=True)

    # Revised offer can now be issued and accepted -> JobApplication transitions to HIRED
    revised = issue_offer(offer=second_draft, actor=domain_env["owner_a"])
    accepted = respond_to_offer(offer=revised, candidate_user=domain_env["seeker_1"], accept=True)
    app.refresh_from_db()
    assert accepted.status == OfferStatus.ACCEPTED
    assert app.status == ApplicationStatus.HIRED


@pytest.mark.django_db
def test_offer_withdraw_requires_owner_or_admin_and_reason(domain_env):
    app = submit_application(candidate_user=domain_env["seeker_1"], job=domain_env["job_a"])
    app = transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=domain_env["recruiter_a"]
    )
    offer = create_offer_draft(application=app, actor=domain_env["owner_a"], salary_amount=120000)
    offer = issue_offer(offer=offer, actor=domain_env["owner_a"])

    with pytest.raises(ApplicationPermissionError):
        withdraw_offer(offer=offer, actor=domain_env["recruiter_a"], reason="Budget freeze")

    with pytest.raises(ApplicationTransitionError):
        withdraw_offer(offer=offer, actor=domain_env["admin_a"], reason="no")

    withdrawn = withdraw_offer(offer=offer, actor=domain_env["admin_a"], reason="Position budget frozen for Q3.")
    assert withdrawn.status == OfferStatus.WITHDRAWN
    assert withdrawn.withdrawn_at is not None


# ---------------------------------------------------------------------------
# 5. Internal Notes & Interviews (Tenant Isolation)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_internal_notes_and_interviews_enforce_tenant_isolation(domain_env):
    app = submit_application(candidate_user=domain_env["seeker_1"], job=domain_env["job_a"])

    note = add_internal_note(application=app, author=domain_env["recruiter_a"], body="Strong Django background.")
    assert note.organization_id == domain_env["org_a"].id

    # VIEWER can read internal notes in same org, cannot write
    assert list_internal_notes_for_employer(application=app, user=domain_env["viewer_a"]).count() == 1
    with pytest.raises(ApplicationPermissionError):
        add_internal_note(application=app, author=domain_env["viewer_a"], body="Viewer note")

    # Candidate and unrelated org cannot read or write internal notes
    with pytest.raises(ApplicationPermissionError):
        list_internal_notes_for_employer(application=app, user=domain_env["seeker_1"])
    with pytest.raises(ApplicationPermissionError):
        list_internal_notes_for_employer(application=app, user=domain_env["owner_b"])
    with pytest.raises(ApplicationPermissionError):
        add_internal_note(application=app, author=domain_env["owner_b"], body="Cross-tenant note")

    # Interviews: valid schedule + cross-org blocked + DB end>start check
    start = timezone.now() + timedelta(days=2)
    end = start + timedelta(hours=1)
    interview = schedule_interview(
        application=app,
        organizer=domain_env["recruiter_a"],
        stage_name="Technical Round 1",
        scheduled_start=start,
        scheduled_end=end,
        mode=InterviewMode.VIDEO,
    )
    assert interview.organization_id == domain_env["org_a"].id

    with pytest.raises(ApplicationPermissionError):
        schedule_interview(
            application=app,
            organizer=domain_env["owner_b"],
            stage_name="Hijack Round",
            scheduled_start=start,
            scheduled_end=end,
        )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ApplicationInterview.objects.create(
                application=app,
                organizer=domain_env["recruiter_a"],
                stage_name="Bad Time",
                scheduled_start=end,
                scheduled_end=start,
            )


# ---------------------------------------------------------------------------
# 6. Audit Integrity, Admin Restrictions & Safe Anonymization
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_append_only_audit_protection_admin_restrictions_and_anonymization(domain_env):
    app = submit_application(
        candidate_user=domain_env["seeker_1"],
        job=domain_env["job_a"],
        document=domain_env["cv_1"],
        cv_consent_accepted=True,
    )
    note = add_internal_note(application=app, author=domain_env["owner_a"], body="Confidential note.")
    history = app.status_history.first()
    consent = app.consent_events.first()
    assert history is not None and consent is not None

    # Append-only records cannot be edited or deleted via ORM
    for record in (history, consent, note):
        with pytest.raises(PermissionError):
            record.save()
        with pytest.raises(PermissionError):
            record.delete()

    # Deleting JobApplication is blocked by PROTECT on audit/history tables
    with pytest.raises(ProtectedError):
        app.delete()

    # Candidate anonymization scrubs PII snapshot while preserving audit history & consent
    updated_count = anonymize_candidate_application_snapshots(candidate_profile=domain_env["profile_1"])
    assert updated_count == 1
    app.refresh_from_db()
    assert app.candidate_snapshot["full_name"] == "Anonymized Candidate"
    assert app.candidate_snapshot["email"] == ""
    assert app.status_history.count() == 1
    assert app.consent_events.count() == 1

    # Admin restrictions verified
    site = AdminSite()
    request = RequestFactory().get("/admin/")
    request.user = domain_env["owner_a"]

    app_admin = JobApplicationAdmin(JobApplication, site)
    assert not app_admin.has_add_permission(request)
    assert not app_admin.has_delete_permission(request, app)
    assert "status" in app_admin.readonly_fields

    doc_admin = ApplicationDocumentAdmin(ApplicationDocument, site)
    assert not doc_admin.has_add_permission(request)
    assert not doc_admin.has_change_permission(request)
    assert not doc_admin.has_delete_permission(request)
    assert "document" in (doc_admin.exclude or ())

    for admin_cls, model_cls in (
        (ApplicationStatusHistoryAdmin, ApplicationStatusHistory),
        (ApplicationDocumentConsentAdmin, ApplicationDocumentConsent),
        (ApplicationInternalNoteAdmin, ApplicationInternalNote),
    ):
        instance = admin_cls(model_cls, site)
        assert not instance.has_add_permission(request)
        assert not instance.has_change_permission(request)
        assert not instance.has_delete_permission(request)

