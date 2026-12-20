"""Comprehensive Phase 6.3 candidate application API, security, storage integration, and concurrency tests."""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User, UserRole
from apps.applications.constants import (
    ApplicationStatus,
    ConsentEventType,
    OutboxEventType,
)
from apps.applications.models import (
    ApplicationDocument,
    ApplicationDocumentConsent,
    ApplicationOutboxEvent,
    JobApplication,
)
from apps.applications.permissions import verify_employer_cv_access_authorization
from apps.applications.services import (
    add_internal_note,
    create_offer_draft,
    submit_application,
    transition_application_status,
)
from apps.applications.state_machine import (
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
from apps.jobs.models import JobCategory, JobPosting, JobStatus, WorkplaceType
from apps.storage.backends import LocalDocumentStorage
from apps.storage.models import CandidateDocument, DocumentStatus, ScanStatus
from apps.storage.scanners import DocumentScanner, ScanResult
from apps.storage.services import delete_candidate_cv, upload_candidate_cv

STRONG_PASSWORD = "Gantav!Phase63Test"
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"


class _CleanScanner(DocumentScanner):
    def scan(self, *, storage_key: str, content: bytes, mime_type: str) -> ScanResult:
        return ScanResult(status=ScanStatus.CLEAN)


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


def _login_client(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _make_seeker(email: str, full_name: str = "Sita Sharma", *, verified: bool = True) -> tuple[User, JobSeekerProfile]:
    user = User.objects.create_user(
        email=email,
        password=STRONG_PASSWORD,
        full_name=full_name,
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE if verified else AccountStatus.UNVERIFIED,
        is_email_verified=verified,
        email_verified_at=timezone.now() if verified else None,
    )
    profile = JobSeekerProfile.objects.create(
        user=user,
        full_name=full_name,
        headline="Django Developer",
        current_location="Kathmandu",
    )
    return user, profile


def _make_cv(
    profile: JobSeekerProfile,
    *,
    status: str = DocumentStatus.ACTIVE,
    scan_status: str = ScanStatus.CLEAN,
    filename: str = "cv.pdf",
) -> CandidateDocument:
    return CandidateDocument.objects.create(
        candidate_profile=profile,
        original_filename=filename,
        storage_key=f"docs/cd/{uuid.uuid4().hex}.pdf",
        storage_backend="local",
        file_extension="pdf",
        mime_type="application/pdf",
        file_size_bytes=1024,
        sha256_checksum=uuid.uuid4().hex + uuid.uuid4().hex,
        is_primary=(status == DocumentStatus.ACTIVE),
        status=status,
        scan_status=scan_status,
    )


@pytest.fixture
def api_env(db):
    cat_eng = JobCategory.objects.create(name="Engineering", slug="engineering")
    cat_fin = JobCategory.objects.create(name="Finance", slug="finance")
    org = EmployerOrganization.objects.create(
        name="Himalaya Tech",
        slug="himalaya-tech",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    owner = User.objects.create_user(
        email="owner@himalaya.com",
        password=STRONG_PASSWORD,
        full_name="Owner User",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
    )
    EmployerMembership.objects.create(user=owner, organization=org, role=MembershipRole.OWNER, is_active=True)

    now = timezone.now()
    job_open = JobPosting.objects.create(
        organization=org,
        created_by=owner,
        updated_by=owner,
        title="Backend Python Developer",
        slug=f"backend-python-{uuid.uuid4().hex[:6]}",
        description="Build reliable Django services.",
        category=cat_eng,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=10),
        expires_at=now + timedelta(days=20),
    )
    job_fin = JobPosting.objects.create(
        organization=org,
        created_by=owner,
        updated_by=owner,
        title="Financial Analyst",
        slug=f"financial-analyst-{uuid.uuid4().hex[:6]}",
        description="Analyze financial models.",
        category=cat_fin,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=10),
        expires_at=now + timedelta(days=20),
    )

    seeker1, profile1 = _make_seeker("seeker1@example.com", "Sita Sharma")
    seeker2, profile2 = _make_seeker("seeker2@example.com", "Ram Thapa")
    cv1 = _make_cv(profile1, filename="sita-resume.pdf")
    cv2 = _make_cv(profile2, filename="ram-resume.pdf")

    return {
        "org": org,
        "owner": owner,
        "job_open": job_open,
        "job_fin": job_fin,
        "seeker1": seeker1,
        "profile1": profile1,
        "seeker2": seeker2,
        "profile2": profile2,
        "cv1": cv1,
        "cv2": cv2,
    }


# ---------------------------------------------------------------------------
# 1-8. Auth, Spoofing, Eligibility, Duplicate & Idempotency
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_anonymous_and_employer_submission_rejected(api_env):
    url = reverse("candidate-application-list-create")
    payload = {"job_id": str(api_env["job_open"].id)}

    # 1. Anonymous rejected
    anon = APIClient()
    resp = anon.post(url, payload, format="json")
    assert resp.status_code in (401, 403)

    # 2. Employer rejected
    emp_client = _login_client(api_env["owner"])
    resp_emp = emp_client.post(url, payload, format="json")
    assert resp_emp.status_code == 403


@pytest.mark.django_db
def test_identity_spoofing_and_cross_candidate_cv_rejected(api_env):
    url = reverse("candidate-application-list-create")
    client = _login_client(api_env["seeker1"])

    # 3. Spoofed identity/status fields rejected with 400
    for spoofed in (
        {"job_id": str(api_env["job_open"].id), "candidate_profile": str(api_env["profile2"].id)},
        {"job_id": str(api_env["job_open"].id), "user_id": str(api_env["seeker2"].id)},
        {"job_id": str(api_env["job_open"].id), "organization_id": str(api_env["org"].id)},
        {"job_id": str(api_env["job_open"].id), "status": ApplicationStatus.HIRED},
    ):
        resp = client.post(url, spoofed, format="json")
        assert resp.status_code == 400

    # 4. Another candidate's CV rejected
    resp_cv = client.post(
        url,
        {
            "job_id": str(api_env["job_open"].id),
            "document_id": str(api_env["cv2"].id),
            "cv_consent_accepted": True,
        },
        format="json",
    )
    assert resp_cv.status_code == 400
    assert JobApplication.objects.count() == 0


@pytest.mark.django_db
def test_ineligible_and_expired_jobs_rejected(api_env):
    url = reverse("candidate-application-list-create")
    client = _login_client(api_env["seeker1"])
    job = api_env["job_open"]

    # 5. Ineligible (DRAFT) job rejected
    job.status = JobStatus.DRAFT
    job.save(update_fields=["status"])
    assert client.post(url, {"job_id": str(job.id)}, format="json").status_code == 400

    # 6. Expired deadline job rejected
    job.status = JobStatus.PUBLISHED
    job.application_deadline = timezone.now() - timedelta(minutes=1)
    job.save(update_fields=["status", "application_deadline"])
    assert client.post(url, {"job_id": str(job.id)}, format="json").status_code == 400


@pytest.mark.django_db
def test_submission_duplicate_and_idempotent_retry(api_env):
    url = reverse("candidate-application-list-create")
    client = _login_client(api_env["seeker1"])
    idem = str(uuid.uuid4())

    payload = {
        "job_id": str(api_env["job_open"].id),
        "document_id": str(api_env["cv1"].id),
        "cv_consent_accepted": True,
        "cover_letter": "Looking forward to contributing.",
    }
    resp1 = client.post(url, payload, format="json", HTTP_IDEMPOTENCY_KEY=idem)
    assert resp1.status_code == 201
    app_id = resp1.data["id"]
    assert resp1.data["selected_document"]["original_filename"] == "sita-resume.pdf"
    assert resp1.data["selected_document"]["has_active_consent"] is True
    assert "storage_key" not in resp1.data["selected_document"]

    # 8. Idempotent retry returns 200 and same application ID without duplicating
    resp_retry = client.post(url, payload, format="json", HTTP_IDEMPOTENCY_KEY=idem)
    assert resp_retry.status_code == 200
    assert resp_retry.data["id"] == app_id
    assert JobApplication.objects.count() == 1

    # 7. Duplicate submission without same idempotency key returns 409 Conflict
    resp_dup = client.post(url, payload, format="json")
    assert resp_dup.status_code == 409
    assert JobApplication.objects.count() == 1


# ---------------------------------------------------------------------------
# 9-14 & 17-18. Ownership/IDOR, Privacy, Consent Revocation & Withdrawal
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_cross_candidate_idor_and_privacy_boundaries(api_env):
    app = submit_application(
        candidate_user=api_env["seeker1"],
        job=api_env["job_open"],
        document=api_env["cv1"],
        cv_consent_accepted=True,
    )
    # Employer adds internal note and DRAFT offer (both must stay invisible to candidate)
    add_internal_note(application=app, author=api_env["owner"], body="Confidential internal note")
    create_offer_draft(application=app, actor=api_env["owner"], salary_amount=150000)

    c1 = _login_client(api_env["seeker1"])
    c2 = _login_client(api_env["seeker2"])

    detail_url = reverse("candidate-application-detail", kwargs={"application_id": app.id})
    history_url = reverse("candidate-application-history", kwargs={"application_id": app.id})
    revoke_url = reverse("candidate-application-revoke-cv-consent", kwargs={"application_id": app.id})
    withdraw_url = reverse("candidate-application-withdraw", kwargs={"application_id": app.id})

    # 9-12. Cross-candidate access denied on every endpoint (404)
    assert c2.get(detail_url).status_code == 404
    assert c2.get(history_url).status_code == 404
    assert c2.post(revoke_url, {}, format="json").status_code == 404
    assert c2.post(withdraw_url, {}, format="json").status_code == 404

    # 17. Candidate cannot directly modify application status via PATCH/PUT
    assert c1.patch(detail_url, {"status": ApplicationStatus.HIRED}, format="json").status_code == 405
    assert c1.put(detail_url, {"status": ApplicationStatus.HIRED}, format="json").status_code == 405

    # 18. Candidate detail/history exposes zero internal notes, draft offers, or internal audit fields
    resp_detail = c1.get(detail_url)
    assert resp_detail.status_code == 200
    assert "internal_notes" not in resp_detail.data
    assert resp_detail.data["offers"] == []  # DRAFT offer hidden
    assert "Confidential internal note" not in str(resp_detail.data)

    resp_hist = c1.get(history_url)
    assert resp_hist.status_code == 200
    assert len(resp_hist.data) == 1
    assert "actor" not in resp_hist.data[0]
    assert "correlation_id" not in resp_hist.data[0]
    assert "actor_organization_id" not in resp_hist.data[0]


@pytest.mark.django_db
def test_consent_revocation_and_withdrawal_endpoints_are_idempotent(api_env):
    app = submit_application(
        candidate_user=api_env["seeker1"],
        job=api_env["job_open"],
        document=api_env["cv1"],
        cv_consent_accepted=True,
    )
    c1 = _login_client(api_env["seeker1"])
    revoke_url = reverse("candidate-application-revoke-cv-consent", kwargs={"application_id": app.id})
    withdraw_url = reverse("candidate-application-withdraw", kwargs={"application_id": app.id})

    # 13 & 14. Consent revocation preserves application status, GRANTED record, and CandidateDocument
    r1 = c1.post(revoke_url, {"reason": "Privacy preference"}, format="json")
    assert r1.status_code == 200
    assert r1.data["consent_revoked"] is True
    assert r1.data["already_revoked"] is False

    app.refresh_from_db()
    assert app.status == ApplicationStatus.SUBMITTED
    assert ApplicationDocumentConsent.objects.filter(application=app, event_type=ConsentEventType.GRANTED).count() == 1
    assert ApplicationDocumentConsent.objects.filter(application=app, event_type=ConsentEventType.REVOKED).count() == 1
    api_env["cv1"].refresh_from_db()
    assert api_env["cv1"].status == DocumentStatus.ACTIVE

    # Repeated revocation is idempotent (no duplicate REVOKED row)
    r2 = c1.post(revoke_url, {}, format="json")
    assert r2.status_code == 200
    assert r2.data["already_revoked"] is True
    assert ApplicationDocumentConsent.objects.filter(application=app, event_type=ConsentEventType.REVOKED).count() == 1

    # Withdrawal transitions to WITHDRAWN and is idempotent on repeat
    w1 = c1.post(withdraw_url, {"reason": "Accepted another offer"}, format="json")
    assert w1.status_code == 200
    assert w1.data["status"] == ApplicationStatus.WITHDRAWN
    assert app.status_history.count() == 2

    w2 = c1.post(withdraw_url, {"reason": "Duplicate click"}, format="json")
    assert w2.status_code == 200
    assert app.status_history.count() == 2  # No duplicate history event

    # Cannot reapply after withdrawal
    list_url = reverse("candidate-application-list-create")
    reapply = c1.post(list_url, {"job_id": str(api_env["job_open"].id)}, format="json")
    assert reapply.status_code == 409


@pytest.mark.django_db
def test_candidate_listing_filters_and_rejected_cannot_be_withdrawn(api_env):
    app1 = submit_application(candidate_user=api_env["seeker1"], job=api_env["job_open"])
    app2 = submit_application(candidate_user=api_env["seeker1"], job=api_env["job_fin"])
    transition_application_status(
        application=app2,
        to_status=ApplicationStatus.REJECTED,
        actor=api_env["owner"],
        reason="Position filled internally.",
    )

    c1 = _login_client(api_env["seeker1"])
    list_url = reverse("candidate-application-list-create")

    resp_all = c1.get(list_url)
    assert resp_all.status_code == 200
    assert resp_all.data["count"] == 2

    resp_cat = c1.get(f"{list_url}?category=engineering")
    assert resp_cat.data["count"] == 1
    assert resp_cat.data["results"][0]["id"] == str(app1.id)

    resp_status = c1.get(f"{list_url}?status=REJECTED")
    assert resp_status.data["count"] == 1
    assert resp_status.data["results"][0]["id"] == str(app2.id)

    # REJECTED application cannot be withdrawn
    withdraw_rejected = c1.post(
        reverse("candidate-application-withdraw", kwargs={"application_id": app2.id}),
        {},
        format="json",
    )
    assert withdraw_rejected.status_code == 400


# ---------------------------------------------------------------------------
# 15 & 16. Storage CV Deletion & Replacement Integration
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_cv_deletion_revokes_consent_and_blocks_employer_authorization(api_env, tmp_path):
    storage = LocalDocumentStorage(root=tmp_path)
    uploaded = SimpleUploadedFile("sita-live.pdf", VALID_PDF_BYTES, content_type="application/pdf")
    cv = upload_candidate_cv(
        candidate_profile=api_env["profile1"],
        uploaded_file=uploaded,
        storage=storage,
        scanner=_CleanScanner(),
    )
    app = submit_application(
        candidate_user=api_env["seeker1"],
        job=api_env["job_open"],
        document=cv,
        cv_consent_accepted=True,
    )

    # Employer authorized before deletion
    ctx = verify_employer_cv_access_authorization(user=api_env["owner"], application=app)
    assert ctx.document.id == cv.id

    # 15. Delete CV via storage service -> automatically revokes consent, blocks auth, preserves app
    delete_candidate_cv(candidate_profile=api_env["profile1"], document_id=cv.id, storage=storage)

    app.refresh_from_db()
    assert app.status == ApplicationStatus.SUBMITTED  # Not auto-withdrawn
    assert ApplicationDocumentConsent.objects.filter(application=app, event_type=ConsentEventType.GRANTED).count() == 1
    assert ApplicationDocumentConsent.objects.filter(application=app, event_type=ConsentEventType.REVOKED).count() == 1
    with pytest.raises(DocumentAuthorizationError):
        verify_employer_cv_access_authorization(user=api_env["owner"], application=app)


@pytest.mark.django_db
def test_cv_replacement_revokes_old_consent_and_does_not_substitute_new_cv(api_env, tmp_path):
    storage = LocalDocumentStorage(root=tmp_path)
    old_file = SimpleUploadedFile("old-cv.pdf", VALID_PDF_BYTES, content_type="application/pdf")
    old_cv = upload_candidate_cv(
        candidate_profile=api_env["profile1"],
        uploaded_file=old_file,
        storage=storage,
        scanner=_CleanScanner(),
    )
    app = submit_application(
        candidate_user=api_env["seeker1"],
        job=api_env["job_open"],
        document=old_cv,
        cv_consent_accepted=True,
    )

    # 16. Replace CV via storage service
    new_file = SimpleUploadedFile("new-cv.pdf", VALID_PDF_BYTES + b"%v2", content_type="application/pdf")
    new_cv = upload_candidate_cv(
        candidate_profile=api_env["profile1"],
        uploaded_file=new_file,
        replace_document_id=old_cv.id,
        storage=storage,
        scanner=_CleanScanner(),
    )
    assert new_cv.status == DocumentStatus.ACTIVE

    app_doc = ApplicationDocument.objects.get(application=app)
    # Replacement CV must NOT silently substitute the existing application's CV
    assert app_doc.source_document_id == old_cv.id
    assert app_doc.document_id != new_cv.id
    assert app_doc.consent_revoked is True
    assert ApplicationDocumentConsent.objects.filter(application=app, event_type=ConsentEventType.REVOKED).count() == 1

    with pytest.raises(DocumentAuthorizationError):
        verify_employer_cv_access_authorization(user=api_env["owner"], application=app)


# ---------------------------------------------------------------------------
# 19 & 20. Rollback Atomicity & Real PostgreSQL Concurrency
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_failed_submission_rollback_leaves_no_orphaned_outbox_events(api_env):
    with patch(
        "apps.applications.services._enqueue_outbox_event",
        side_effect=RuntimeError("simulated-failure-after-app-create"),
    ):
        with pytest.raises(RuntimeError):
            submit_application(
                candidate_user=api_env["seeker1"],
                job=api_env["job_open"],
                document=api_env["cv1"],
                cv_consent_accepted=True,
            )

    assert JobApplication.objects.count() == 0
    assert ApplicationDocument.objects.count() == 0
    assert ApplicationDocumentConsent.objects.count() == 0
    assert ApplicationOutboxEvent.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_postgresql_submissions_create_exactly_one_application():
    cat = JobCategory.objects.create(name="Concurrency Cat", slug=f"conc-{uuid.uuid4().hex[:6]}")
    org = EmployerOrganization.objects.create(
        name="Conc Org",
        slug=f"conc-org-{uuid.uuid4().hex[:6]}",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    owner = User.objects.create_user(
        email=f"owner-{uuid.uuid4().hex[:6]}@example.com",
        password=STRONG_PASSWORD,
        full_name="Owner",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
    )
    now = timezone.now()
    job = JobPosting.objects.create(
        organization=org,
        created_by=owner,
        updated_by=owner,
        title="Concurrent Job",
        slug=f"conc-job-{uuid.uuid4().hex[:6]}",
        description="Concurrency test job posting.",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=5),
        expires_at=now + timedelta(days=10),
    )
    seeker, _profile = _make_seeker(f"conc-seeker-{uuid.uuid4().hex[:6]}@example.com", "Concurrent Seeker")

    def _attempt(_idx: int) -> str:
        connections.close_all()
        try:
            submit_application(candidate_user=seeker, job=job)
            return "created"
        except DuplicateApplicationError:
            return "duplicate"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_attempt, range(4)))

    assert results.count("created") == 1
    assert results.count("duplicate") == 3
    assert JobApplication.objects.filter(job=job).count() == 1
    assert ApplicationOutboxEvent.objects.filter(
        application__job=job,
        event_type=OutboxEventType.APPLICATION_SUBMITTED,
    ).count() == 1


@pytest.mark.django_db
def test_candidate_interview_visibility_ordering_and_privacy(settings) -> None:
    """Phase 7.1.2: Candidate sees own interviews in deterministic order; employer-only fields excluded."""
    from apps.applications.constants import InterviewMode, InterviewOutcome, InterviewStatus
    from apps.applications.models import ApplicationInterview

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    now = timezone.now()
    org = EmployerOrganization.objects.create(
        name=f"Int Org {uuid.uuid4().hex[:5]}",
        slug=f"int-org-{uuid.uuid4().hex[:6]}",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    employer = User.objects.create_user(
        email=f"int-emp-{uuid.uuid4().hex[:6]}@example.com",
        password=STRONG_PASSWORD,
        full_name="Recruiter",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    EmployerMembership.objects.create(user=employer, organization=org, role=MembershipRole.OWNER, is_active=True)
    cat = JobCategory.objects.create(name=f"IntCat {uuid.uuid4().hex[:5]}", slug=f"intcat-{uuid.uuid4().hex[:6]}")
    job = JobPosting.objects.create(
        organization=org,
        created_by=employer,
        title="Backend Engineer",
        slug=f"int-job-{uuid.uuid4().hex[:6]}",
        description="Role description",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=5),
        expires_at=now + timedelta(days=10),
    )
    seeker, _ = _make_seeker(f"int-seeker-{uuid.uuid4().hex[:6]}@example.com")
    other, _ = _make_seeker(f"int-other-{uuid.uuid4().hex[:6]}@example.com")
    app = submit_application(candidate_user=seeker, job=job)

    # Empty interviews list when none exist
    res_empty = _login_client(seeker).get(reverse("candidate-application-detail", args=[app.id]))
    assert res_empty.status_code == 200
    assert res_empty.json()["interviews"] == []

    # Create two interviews out of chronological order with employer-only fields
    i_later = ApplicationInterview.objects.create(
        application=app,
        organizer=employer,
        stage_name="Final Round",
        mode=InterviewMode.ONSITE,
        scheduled_start=now + timedelta(days=3),
        scheduled_end=now + timedelta(days=3, hours=1),
        timezone_name="Asia/Kathmandu",
        location_or_instructions="Kathmandu Office, Floor 3",
        status=InterviewStatus.SCHEDULED,
        outcome=InterviewOutcome.STRONG_YES,
        internal_feedback="SECRET_INTERNAL_NOTE_1",
    )
    i_earlier = ApplicationInterview.objects.create(
        application=app,
        organizer=employer,
        stage_name="Phone Screen",
        mode=InterviewMode.VIDEO,
        scheduled_start=now + timedelta(days=1),
        scheduled_end=now + timedelta(days=1, minutes=45),
        timezone_name="Asia/Kathmandu",
        location_or_instructions="https://meet.example.test/abc",
        status=InterviewStatus.CANCELLED,
        outcome=InterviewOutcome.NO_SHOW if hasattr(InterviewOutcome, "NO_SHOW") else InterviewOutcome.PENDING,
        internal_feedback="SECRET_INTERNAL_NOTE_2",
    )

    res = _login_client(seeker).get(reverse("candidate-application-detail", args=[app.id]))
    assert res.status_code == 200
    interviews = res.json()["interviews"]
    assert [item["id"] for item in interviews] == [str(i_earlier.id), str(i_later.id)]
    for item in interviews:
        assert "internal_feedback" not in item
        assert "outcome" not in item
        assert "organizer" not in item
    assert "SECRET_INTERNAL_NOTE" not in res.content.decode("utf-8")

    # Another candidate cannot access application
    assert _login_client(other).get(reverse("candidate-application-detail", args=[app.id])).status_code == 404


@pytest.mark.django_db
def test_candidate_offer_respond_lifecycle_auth_and_csrf(settings) -> None:
    """Phase 7.1.2: Accept/decline, invalid states, strict validation, ownership, and CSRF."""
    from apps.applications.constants import OfferStatus
    from apps.applications.models import ApplicationStatusHistory
    from apps.applications.services import issue_offer, withdraw_offer

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    now = timezone.now()
    org = EmployerOrganization.objects.create(
        name=f"Off Org {uuid.uuid4().hex[:5]}",
        slug=f"off-org-{uuid.uuid4().hex[:6]}",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    employer = User.objects.create_user(
        email=f"off-emp-{uuid.uuid4().hex[:6]}@example.com",
        password=STRONG_PASSWORD,
        full_name="Owner",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    EmployerMembership.objects.create(user=employer, organization=org, role=MembershipRole.OWNER, is_active=True)
    cat = JobCategory.objects.create(name=f"OffCat {uuid.uuid4().hex[:5]}", slug=f"offcat-{uuid.uuid4().hex[:6]}")
    job1 = JobPosting.objects.create(
        organization=org,
        created_by=employer,
        title="Engineer 1",
        slug=f"off-job1-{uuid.uuid4().hex[:6]}",
        description="Role 1",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=5),
        expires_at=now + timedelta(days=10),
    )
    job2 = JobPosting.objects.create(
        organization=org,
        created_by=employer,
        title="Engineer 2",
        slug=f"off-job2-{uuid.uuid4().hex[:6]}",
        description="Role 2",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=5),
        expires_at=now + timedelta(days=10),
    )
    seeker, _ = _make_seeker(f"off-seeker-{uuid.uuid4().hex[:6]}@example.com")
    other, _ = _make_seeker(f"off-other-{uuid.uuid4().hex[:6]}@example.com")
    unverified, _ = _make_seeker(f"off-unver-{uuid.uuid4().hex[:6]}@example.com", verified=False)

    app1 = submit_application(candidate_user=seeker, job=job1)
    app2 = submit_application(candidate_user=seeker, job=job2)
    transition_application_status(application=app1, actor=employer, to_status=ApplicationStatus.UNDER_REVIEW)
    transition_application_status(application=app1, actor=employer, to_status=ApplicationStatus.SHORTLISTED)
    transition_application_status(application=app1, actor=employer, to_status=ApplicationStatus.INTERVIEW)

    # Draft offer hidden (404)
    draft = create_offer_draft(application=app1, actor=employer, salary_amount=100000)
    url_draft = reverse("candidate-application-offer-respond", args=[app1.id, draft.id])
    assert _login_client(seeker).post(url_draft, {"accept": True}, format="json").status_code == 404

    # Issue offer
    offer1 = issue_offer(offer=draft, actor=employer)
    offer1.expires_at = now + timedelta(days=2)
    offer1.save(update_fields=["expires_at", "updated_at"])
    url1 = reverse("candidate-application-offer-respond", args=[app1.id, offer1.id])

    # Auth & isolation negative checks
    assert APIClient().post(url1, {"accept": True}, format="json").status_code == 403
    assert _login_client(unverified).post(url1, {"accept": True}, format="json").status_code == 403
    assert _login_client(employer).post(url1, {"accept": True}, format="json").status_code == 403
    assert _login_client(other).post(url1, {"accept": True}, format="json").status_code == 404
    # Mismatched application_id
    assert _login_client(seeker).post(
        reverse("candidate-application-offer-respond", args=[app2.id, offer1.id]),
        {"accept": True},
        format="json",
    ).status_code == 404

    # Suspended account rejected (403)
    seeker.account_status = AccountStatus.SUSPENDED
    seeker.save(update_fields=["account_status", "is_active", "updated_at"])
    assert _login_client(seeker).post(url1, {"accept": True}, format="json").status_code == 403
    seeker.account_status = AccountStatus.ACTIVE
    seeker.is_active = True
    seeker.save(update_fields=["account_status", "is_active", "updated_at"])

    # Strict boolean & unknown field validation
    assert _login_client(seeker).post(url1, {"accept": "true"}, format="json").status_code == 400
    assert _login_client(seeker).post(url1, {"accept": True, "status": "ACCEPTED"}, format="json").status_code == 400

    # Expired offer rejected (400)
    offer1.expires_at = now - timedelta(minutes=1)
    offer1.save(update_fields=["expires_at", "updated_at"])
    assert _login_client(seeker).post(url1, {"accept": True}, format="json").status_code == 400
    offer1.expires_at = now + timedelta(days=2)
    offer1.save(update_fields=["expires_at", "updated_at"])

    # Real CSRF enforcement + Decline
    csrf_client = APIClient(enforce_csrf_checks=True)
    assert csrf_client.login(email=seeker.email, password=STRONG_PASSWORD)
    assert csrf_client.post(url1, {"accept": False}, format="json").status_code == 403
    token = csrf_client.get("/api/v1/auth/csrf/").cookies["csrftoken"].value
    dec_res = csrf_client.post(
        url1,
        {"accept": False, "response_note": "Thank you, declining this round."},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert dec_res.status_code == 200
    assert dec_res.json()["offer"]["status"] == OfferStatus.DECLINED
    assert dec_res.json()["application_status"] == ApplicationStatus.OFFERED
    assert ApplicationOutboxEvent.objects.filter(
        application=app1, event_type=OutboxEventType.OFFER_DECLINED
    ).count() == 1
    # Replay on declined offer rejected
    assert csrf_client.post(url1, {"accept": True}, format="json", HTTP_X_CSRFTOKEN=token).status_code == 400

    # Withdrawn offer rejected
    offer_w = issue_offer(offer=create_offer_draft(application=app1, actor=employer, salary_amount=110000), actor=employer)
    withdraw_offer(offer=offer_w, actor=employer, reason="Role revised before acceptance.")
    assert _login_client(seeker).post(
        reverse("candidate-application-offer-respond", args=[app1.id, offer_w.id]),
        {"accept": True},
        format="json",
    ).status_code == 400

    # Accept revised offer -> ACCEPTED + HIRED + history + outbox
    offer_ok = issue_offer(offer=create_offer_draft(application=app1, actor=employer, salary_amount=120000), actor=employer)
    url_ok = reverse("candidate-application-offer-respond", args=[app1.id, offer_ok.id])
    acc_res = csrf_client.post(
        url_ok,
        {"accept": True, "response_note": "Excited to join!"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert acc_res.status_code == 200
    body = acc_res.json()
    assert body["offer"]["status"] == OfferStatus.ACCEPTED
    assert body["application_status"] == ApplicationStatus.HIRED
    assert body["responded_at"] is not None
    app1.refresh_from_db()
    assert app1.status == ApplicationStatus.HIRED
    assert app1.hired_at is not None
    assert ApplicationStatusHistory.objects.filter(application=app1, to_status=ApplicationStatus.HIRED).count() == 1
    assert ApplicationOutboxEvent.objects.filter(
        application=app1, event_type=OutboxEventType.OFFER_ACCEPTED
    ).count() == 1
    # Replay on accepted offer rejected
    assert csrf_client.post(url_ok, {"accept": False}, format="json", HTTP_X_CSRFTOKEN=token).status_code == 400


@pytest.mark.django_db(transaction=True)
def test_concurrent_postgresql_offer_accept_and_decline() -> None:
    """Phase 7.1.2: Concurrent accept + decline on the same ISSUED offer allows exactly one winner."""
    import threading
    from apps.applications.constants import OfferStatus
    from apps.applications.services import issue_offer, respond_to_offer
    from apps.applications.state_machine import ApplicationTransitionError

    now = timezone.now()
    org = EmployerOrganization.objects.create(
        name=f"ConcOff {uuid.uuid4().hex[:5]}",
        slug=f"concoff-{uuid.uuid4().hex[:6]}",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    employer = User.objects.create_user(
        email=f"concoff-emp-{uuid.uuid4().hex[:6]}@example.com",
        password=STRONG_PASSWORD,
        full_name="Owner",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    EmployerMembership.objects.create(user=employer, organization=org, role=MembershipRole.OWNER, is_active=True)
    cat = JobCategory.objects.create(name=f"COCat {uuid.uuid4().hex[:5]}", slug=f"cocat-{uuid.uuid4().hex[:6]}")
    job = JobPosting.objects.create(
        organization=org,
        created_by=employer,
        title="Concurrent Offer Role",
        slug=f"concoff-job-{uuid.uuid4().hex[:6]}",
        description="Role",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=5),
        expires_at=now + timedelta(days=10),
    )
    seeker, _ = _make_seeker(f"concoff-seeker-{uuid.uuid4().hex[:6]}@example.com")
    app = submit_application(candidate_user=seeker, job=job)
    transition_application_status(application=app, actor=employer, to_status=ApplicationStatus.UNDER_REVIEW)
    transition_application_status(application=app, actor=employer, to_status=ApplicationStatus.SHORTLISTED)
    transition_application_status(application=app, actor=employer, to_status=ApplicationStatus.INTERVIEW)
    offer = issue_offer(offer=create_offer_draft(application=app, actor=employer, salary_amount=150000), actor=employer)

    barrier = threading.Barrier(2)

    def _worker(accept_flag: bool) -> str:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            respond_to_offer(offer=offer, candidate_user=seeker, accept=accept_flag)
            return "ok_accept" if accept_flag else "ok_decline"
        except ApplicationTransitionError:
            return "rejected"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_worker, [True, False]))

    assert results.count("rejected") == 1
    assert len([r for r in results if r.startswith("ok_")]) == 1
    offer.refresh_from_db()
    assert offer.status in (OfferStatus.ACCEPTED, OfferStatus.DECLINED)
    assert ApplicationOutboxEvent.objects.filter(
        application=app,
        event_type__in=[OutboxEventType.OFFER_ACCEPTED, OutboxEventType.OFFER_DECLINED],
    ).count() == 1
