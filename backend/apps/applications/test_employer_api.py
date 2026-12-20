"""Comprehensive Phase 6.4 employer recruitment API, tenant isolation, 7-gate CV, and race tests."""
from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections
from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User, UserRole
from apps.applications.constants import (
    ApplicationStatus,
    DocumentAccessResult,
    InterviewMode,
    InterviewStatus,
    OfferStatus,
)
from apps.applications.models import (
    ApplicationDocument,
    DocumentAccessLog,
    JobApplication,
)
from apps.applications.services import (
    prepare_employer_cv_download,
    revoke_cv_consent,
    submit_application,
    transition_application_status,
    withdraw_application,
)
from apps.applications.state_machine import (
    ApplicationDomainError,
    ApplicationPermissionError,
    DocumentAuthorizationError,
)
from apps.candidates.models import JobSeekerProfile
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.jobs.models import JobCategory, JobPosting, JobStatus, WorkplaceType
from apps.storage.backends import (
    DocumentStorageBackend,
    LocalDocumentStorage,
    StorageOperationError,
    StoredObjectMetadata,
)
from apps.storage.models import CandidateDocument, DocumentStatus, ScanStatus
from apps.storage.scanners import DocumentScanner, ScanResult
from apps.storage.services import delete_candidate_cv, upload_candidate_cv

STRONG_PASSWORD = "Gantav!Phase64Test"
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"


class _CleanScanner(DocumentScanner):
    def scan(self, *, storage_key: str, content: bytes, mime_type: str) -> ScanResult:
        return ScanResult(status=ScanStatus.CLEAN)


class _FakeR2Adapter(DocumentStorageBackend):
    """Isolated test adapter simulating R2 signed URL issuance without live credentials."""

    backend_name = "r2"

    def __init__(self, *, fail_signing: bool = False) -> None:
        self.fail_signing = fail_signing
        self.calls: list[dict[str, object]] = []

    def put_object(self, *, key: str, content: bytes, content_type: str) -> None:
        pass

    def open_object(self, *, key: str):
        raise NotImplementedError

    def delete_object(self, *, key: str) -> None:
        pass

    def object_exists(self, *, key: str) -> bool:
        return True

    def head_object(self, *, key: str) -> StoredObjectMetadata:
        return StoredObjectMetadata(key=key, size_bytes=1024, content_type="application/pdf")

    def generate_download_url(
        self,
        *,
        key: str,
        filename: str,
        content_type: str,
        expires_in: int | None = None,
    ) -> str | None:
        if self.fail_signing:
            raise StorageOperationError("simulated-r2-signing-failure")
        self.calls.append(
            {"key": key, "filename": filename, "content_type": content_type, "expires_in": expires_in}
        )
        return f"https://private.r2.example.com/{key}?X-Amz-Expires={expires_in}&sig=secret123"


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


def _client_for(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _make_employer(
    email: str,
    org: EmployerOrganization,
    *,
    role: str = MembershipRole.OWNER,
    active_membership: bool = True,
) -> User:
    user = User.objects.create_user(
        email=email,
        password=STRONG_PASSWORD,
        full_name=f"{role.title()} User",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
    )
    EmployerMembership.objects.create(
        user=user,
        organization=org,
        role=role,
        is_active=active_membership,
    )
    return user


def _make_seeker(email: str, full_name: str = "Sita Sharma") -> tuple[User, JobSeekerProfile]:
    user = User.objects.create_user(
        email=email,
        password=STRONG_PASSWORD,
        full_name=full_name,
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
    )
    profile = JobSeekerProfile.objects.create(
        user=user,
        full_name=full_name,
        headline="Senior Engineer",
        current_location="Kathmandu",
    )
    return user, profile


@pytest.fixture
def emp_env(db, tmp_path):
    storage = LocalDocumentStorage(root=tmp_path)
    cat = JobCategory.objects.create(name="Engineering", slug="engineering")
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
    owner_a = _make_employer("owner-a@himalaya.com", org_a, role=MembershipRole.OWNER)
    admin_a = _make_employer("admin-a@himalaya.com", org_a, role=MembershipRole.ADMIN)
    recruiter_a = _make_employer("recruiter-a@himalaya.com", org_a, role=MembershipRole.RECRUITER)
    viewer_a = _make_employer("viewer-a@himalaya.com", org_a, role=MembershipRole.VIEWER)
    inactive_a = _make_employer("inactive-a@himalaya.com", org_a, role=MembershipRole.OWNER, active_membership=False)
    owner_b = _make_employer("owner-b@everest.com", org_b, role=MembershipRole.OWNER)

    now = timezone.now()
    job_a = JobPosting.objects.create(
        organization=org_a,
        created_by=owner_a,
        updated_by=owner_a,
        title="Django Architect",
        slug=f"django-arch-{uuid.uuid4().hex[:6]}",
        description="Lead backend architecture.",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=10),
        expires_at=now + timedelta(days=20),
    )
    job_a_nocv = JobPosting.objects.create(
        organization=org_a,
        created_by=owner_a,
        updated_by=owner_a,
        title="Support Role",
        slug=f"support-{uuid.uuid4().hex[:6]}",
        description="Customer support role.",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=10),
        expires_at=now + timedelta(days=20),
    )

    seeker, profile = _make_seeker("seeker@example.com", "Sita Sharma")
    cv = upload_candidate_cv(
        candidate_profile=profile,
        uploaded_file=SimpleUploadedFile('sita "resume"\r\n.pdf', VALID_PDF_BYTES, content_type="application/pdf"),
        storage=storage,
        scanner=_CleanScanner(),
    )
    app_a = submit_application(
        candidate_user=seeker,
        job=job_a,
        document=cv,
        cv_consent_accepted=True,
        cover_letter="Ready to build GANTAV.",
    )
    app_a_nocv = submit_application(
        candidate_user=seeker,
        job=job_a_nocv,
        document=None,
    )

    return {
        "storage": storage,
        "org_a": org_a,
        "org_b": org_b,
        "owner_a": owner_a,
        "admin_a": admin_a,
        "recruiter_a": recruiter_a,
        "viewer_a": viewer_a,
        "inactive_a": inactive_a,
        "owner_b": owner_b,
        "job_a": job_a,
        "seeker": seeker,
        "profile": profile,
        "cv": cv,
        "app_a": app_a,
        "app_a_nocv": app_a_nocv,
    }


# ---------------------------------------------------------------------------
# 1-7 & 10-11. Tenant Isolation, Auth, Inactive Membership & Org Suspension
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_anonymous_and_cross_org_isolation_across_all_employer_endpoints(emp_env):
    app_id = emp_env["app_a"].id
    list_url = reverse("employer-application-list")
    detail_url = reverse("employer-application-detail", kwargs={"application_id": app_id})
    trans_url = reverse("employer-application-transition", kwargs={"application_id": app_id})
    notes_url = reverse("employer-application-notes", kwargs={"application_id": app_id})
    interviews_url = reverse("employer-application-interviews", kwargs={"application_id": app_id})
    offers_url = reverse("employer-application-offers", kwargs={"application_id": app_id})
    cv_url = reverse("employer-application-cv-download", kwargs={"application_id": app_id})

    # 1. Anonymous rejected
    anon = APIClient()
    assert anon.get(list_url).status_code in (401, 403)
    assert anon.post(cv_url).status_code in (401, 403)

    # 2-7. Cross-org employer (org_b) sees zero org_a apps & gets 404 on every org_a endpoint
    c_b = _client_for(emp_env["owner_b"])
    resp_list = c_b.get(list_url)
    assert resp_list.status_code == 200
    assert resp_list.data["count"] == 0
    assert resp_list.data["status_counts"] == {}
    # Spoofing org_a organization_id in query param returns 403
    assert c_b.get(f"{list_url}?organization_id={emp_env['org_a'].id}").status_code == 403

    assert c_b.get(detail_url).status_code == 404
    assert c_b.post(trans_url, {"to_status": ApplicationStatus.UNDER_REVIEW}, format="json").status_code == 404
    assert c_b.get(notes_url).status_code == 404
    assert c_b.post(notes_url, {"body": "Cross-org note"}, format="json").status_code == 404
    assert c_b.get(interviews_url).status_code == 404
    assert c_b.get(offers_url).status_code == 404
    assert c_b.post(cv_url).status_code == 404

    # 10. Inactive membership in org_a gets 0 apps & 404 on org_a endpoints
    c_inactive = _client_for(emp_env["inactive_a"])
    assert c_inactive.get(list_url).data["count"] == 0
    assert c_inactive.get(detail_url).status_code == 404
    assert c_inactive.post(cv_url).status_code == 404

    # 11. Rejected/suspended organization blocks writes & CV downloads
    emp_env["org_a"].verification_status = OrganizationVerificationStatus.REJECTED
    emp_env["org_a"].save(update_fields=["verification_status"])
    c_owner = _client_for(emp_env["owner_a"])
    assert c_owner.post(trans_url, {"to_status": ApplicationStatus.UNDER_REVIEW}, format="json").status_code == 403
    assert c_owner.post(cv_url).status_code == 403


# ---------------------------------------------------------------------------
# 8-9 & 28-30. Role Restrictions, Transitions, Notes, Interviews & Offers
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_role_matrix_for_transitions_notes_interviews_offers_and_viewer_masking(emp_env):
    app = emp_env["app_a"]
    detail_url = reverse("employer-application-detail", kwargs={"application_id": app.id})
    trans_url = reverse("employer-application-transition", kwargs={"application_id": app.id})
    notes_url = reverse("employer-application-notes", kwargs={"application_id": app.id})
    interviews_url = reverse("employer-application-interviews", kwargs={"application_id": app.id})
    offers_url = reverse("employer-application-offers", kwargs={"application_id": app.id})

    c_owner = _client_for(emp_env["owner_a"])
    c_admin = _client_for(emp_env["admin_a"])
    c_recruiter = _client_for(emp_env["recruiter_a"])
    c_viewer = _client_for(emp_env["viewer_a"])

    # Detail never exposes storage_key or signed URL; VIEWER has candidate email masked
    resp_viewer = c_viewer.get(detail_url)
    assert resp_viewer.status_code == 200
    assert "email" not in resp_viewer.data["candidate_snapshot"]
    assert resp_viewer.data["selected_document"]["is_download_eligible"] is False
    assert "download_url" not in str(resp_viewer.data)
    assert "storage_key" not in str(resp_viewer.data)

    # VIEWER cannot transition, add notes, schedule interviews, or create offers
    assert c_viewer.post(trans_url, {"to_status": ApplicationStatus.UNDER_REVIEW}, format="json").status_code == 403
    assert c_viewer.post(notes_url, {"body": "Viewer note"}, format="json").status_code == 403
    assert c_viewer.post(offers_url, {"salary_amount": 100000}, format="json").status_code == 403

    # RECRUITER can transition to SHORTLISTED, add notes, schedule/update/cancel interviews
    assert c_recruiter.post(trans_url, {"to_status": ApplicationStatus.SHORTLISTED}, format="json").status_code == 200
    # Employer cannot mark WITHDRAWN
    assert c_owner.post(trans_url, {"to_status": ApplicationStatus.WITHDRAWN}, format="json").status_code == 403
    # RECRUITER cannot bypass offer rules by transitioning directly to OFFERED
    assert c_recruiter.post(trans_url, {"to_status": ApplicationStatus.OFFERED}, format="json").status_code == 403

    # Notes: RECRUITER creates; VIEWER reads; candidate never sees notes
    assert c_recruiter.post(notes_url, {"body": "Top Django candidate"}, format="json").status_code == 201
    assert len(c_viewer.get(notes_url).data) == 1
    c_seeker = _client_for(emp_env["seeker"])
    seeker_detail = c_seeker.get(reverse("candidate-application-detail", kwargs={"application_id": app.id}))
    assert "Top Django candidate" not in str(seeker_detail.data)

    # Interviews: schedule -> patch -> cancel
    start = timezone.now() + timedelta(days=2)
    end = start + timedelta(hours=1)
    r_int = c_recruiter.post(
        interviews_url,
        {
            "stage_name": "Technical Round",
            "mode": InterviewMode.VIDEO,
            "scheduled_start": start.isoformat(),
            "scheduled_end": end.isoformat(),
            "timezone_name": "Asia/Kathmandu",
            "advance_to_interview_status": True,
        },
        format="json",
    )
    assert r_int.status_code == 201
    int_id = r_int.data["id"]

    patch_url = reverse("employer-interview-update", kwargs={"interview_id": int_id})
    cancel_url = reverse("employer-interview-cancel", kwargs={"interview_id": int_id})
    assert c_viewer.patch(patch_url, {"stage_name": "Hacked"}, format="json").status_code == 403
    assert _client_for(emp_env["owner_b"]).patch(patch_url, {"stage_name": "Cross"}, format="json").status_code == 404
    assert c_recruiter.patch(patch_url, {"internal_feedback": "Strong SQL skills"}, format="json").status_code == 200
    assert c_recruiter.post(cancel_url, {"reason": "Rescheduling"}, format="json").status_code == 200
    assert c_recruiter.post(cancel_url, {"reason": "Already cancelled"}, format="json").status_code == 400

    # Offers: RECRUITER denied create/issue/withdraw; ADMIN creates; OWNER issues & withdraws
    assert c_recruiter.post(offers_url, {"salary_amount": 180000}, format="json").status_code == 403
    r_offer = c_admin.post(offers_url, {"salary_amount": 180000, "terms_summary": "Full-time"}, format="json")
    assert r_offer.status_code == 201
    offer_id = r_offer.data["id"]

    # DRAFT offer hidden from RECRUITER and VIEWER
    assert c_recruiter.get(offers_url).data == []
    assert len(c_owner.get(offers_url).data) == 1

    issue_url = reverse("employer-offer-issue", kwargs={"offer_id": offer_id})
    withdraw_url = reverse("employer-offer-withdraw", kwargs={"offer_id": offer_id})
    assert c_recruiter.post(issue_url).status_code == 403
    assert _client_for(emp_env["owner_b"]).post(issue_url).status_code == 404

    r_issued = c_owner.post(issue_url)
    assert r_issued.status_code == 200
    assert r_issued.data["status"] == OfferStatus.ISSUED

    assert c_recruiter.post(withdraw_url, {"reason": "No auth"}, format="json").status_code == 403
    r_wd = c_admin.post(withdraw_url, {"reason": "Role placed on hold."}, format="json")
    assert r_wd.status_code == 200
    assert r_wd.data["status"] == OfferStatus.WITHDRAWN


# ---------------------------------------------------------------------------
# 12-24. Seven-Gate CV Authorization, 90s Signed URL, Sanitization & Audit Log
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_seven_gate_cv_download_signed_url_ttl_sanitization_and_audit_log(emp_env, caplog):
    app = emp_env["app_a"]
    cv_url = reverse("employer-application-cv-download", kwargs={"application_id": app.id})
    fake_r2 = _FakeR2Adapter()

    # 9. VIEWER denied CV download + DENIED DocumentAccessLog created
    r_viewer = _client_for(emp_env["viewer_a"]).post(cv_url)
    assert r_viewer.status_code == 403
    denied_log = DocumentAccessLog.objects.filter(application=app, access_result=DocumentAccessResult.DENIED).first()
    assert denied_log is not None
    assert denied_log.denial_reason == "ROLE_DENIED"

    # 21-24. OWNER succeeds with 90s TTL, sanitized filename, no-store cache headers, and GRANTED audit log
    with caplog.at_level(logging.DEBUG):
        with patch("apps.applications.services.get_document_storage", return_value=fake_r2):
            r_ok = _client_for(emp_env["owner_a"]).post(cv_url)

    assert r_ok.status_code == 200
    assert r_ok.data["expires_in"] == 90
    assert r_ok.data["expires_in"] <= 120
    assert '"' not in r_ok.data["filename"] and "\r" not in r_ok.data["filename"]
    assert "no-store" in r_ok["Cache-Control"]
    assert r_ok["X-Content-Type-Options"] == "nosniff"
    assert len(fake_r2.calls) == 1
    assert fake_r2.calls[0]["expires_in"] == 90

    # Signed URL is NOT persisted in DocumentAccessLog and NOT logged
    granted_log = DocumentAccessLog.objects.get(id=r_ok.data["access_log_id"])
    assert granted_log.access_result == DocumentAccessResult.GRANTED
    assert "sig=secret123" not in str(granted_log.metadata)
    assert "sig=secret123" not in caplog.text

    # Append-only & PROTECT enforced on DocumentAccessLog
    with pytest.raises(PermissionError):
        granted_log.save()
    with pytest.raises(PermissionError):
        granted_log.delete()
    with pytest.raises(ProtectedError):
        app.delete()

    # Signing failure returns 503 and does NOT create a GRANTED log
    before_granted = DocumentAccessLog.objects.filter(access_result=DocumentAccessResult.GRANTED).count()
    failing_r2 = _FakeR2Adapter(fail_signing=True)
    with patch("apps.applications.services.get_document_storage", return_value=failing_r2):
        r_fail = _client_for(emp_env["owner_a"]).post(cv_url)
    assert r_fail.status_code == 503
    assert DocumentAccessLog.objects.filter(access_result=DocumentAccessResult.GRANTED).count() == before_granted

    # TTL > 120s rejected by service
    with pytest.raises(ApplicationDomainError):
        prepare_employer_cv_download(user=emp_env["owner_a"], application=app, storage=fake_r2, ttl_seconds=121)


@pytest.mark.django_db
def test_cv_download_fails_closed_for_all_ineligible_document_and_consent_states(emp_env):
    fake_r2 = _FakeR2Adapter()
    owner = emp_env["owner_a"]
    app = emp_env["app_a"]

    # 12 & 14. Missing consent / application without CV
    with pytest.raises(DocumentAuthorizationError):
        prepare_employer_cv_download(user=owner, application=emp_env["app_a_nocv"], storage=fake_r2)

    # 20. Checksum mismatch rejected
    app_doc = ApplicationDocument.objects.get(application=app)
    orig_checksum = app_doc.sha256_checksum
    ApplicationDocument.objects.filter(pk=app_doc.pk).update(sha256_checksum="0" * 64)
    with pytest.raises(DocumentAuthorizationError):
        prepare_employer_cv_download(user=owner, application=app, storage=fake_r2)
    ApplicationDocument.objects.filter(pk=app_doc.pk).update(sha256_checksum=orig_checksum)

    # 16-17. Quarantined / infected document rejected
    CandidateDocument.objects.filter(pk=emp_env["cv"].pk).update(
        status=DocumentStatus.QUARANTINED, scan_status=ScanStatus.INFECTED, is_primary=False
    )
    with pytest.raises(DocumentAuthorizationError):
        prepare_employer_cv_download(user=owner, application=app, storage=fake_r2)
    CandidateDocument.objects.filter(pk=emp_env["cv"].pk).update(
        status=DocumentStatus.ACTIVE, scan_status=ScanStatus.CLEAN, is_primary=True
    )

    # 13. Revoked consent rejected
    revoke_cv_consent(application=app, candidate_user=emp_env["seeker"], reason="Revoked")
    with pytest.raises(DocumentAuthorizationError):
        prepare_employer_cv_download(user=owner, application=app, storage=fake_r2)


# ---------------------------------------------------------------------------
# 25-27. Real PostgreSQL Concurrency Race Tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_postgresql_concurrent_revocation_deletion_and_membership_races(tmp_path):
    storage = LocalDocumentStorage(root=tmp_path)
    fake_r2 = _FakeR2Adapter()
    cat = JobCategory.objects.create(name="Race Cat", slug=f"race-{uuid.uuid4().hex[:6]}")
    org = EmployerOrganization.objects.create(
        name="Race Org",
        slug=f"race-org-{uuid.uuid4().hex[:6]}",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    owner = _make_employer(f"owner-{uuid.uuid4().hex[:6]}@race.com", org, role=MembershipRole.OWNER)
    now = timezone.now()
    job = JobPosting.objects.create(
        organization=org,
        created_by=owner,
        updated_by=owner,
        title="Race Job",
        slug=f"race-job-{uuid.uuid4().hex[:6]}",
        description="Concurrency verification job.",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=5),
        expires_at=now + timedelta(days=10),
    )
    seeker, profile = _make_seeker(f"seeker-{uuid.uuid4().hex[:6]}@race.com", "Race Seeker")
    cv = upload_candidate_cv(
        candidate_profile=profile,
        uploaded_file=SimpleUploadedFile("race.pdf", VALID_PDF_BYTES, content_type="application/pdf"),
        storage=storage,
        scanner=_CleanScanner(),
    )
    app = submit_application(
        candidate_user=seeker,
        job=job,
        document=cv,
        cv_consent_accepted=True,
    )

    # 25. Concurrent consent revocation vs employer CV download
    def _do_revoke():
        connections.close_all()
        try:
            revoke_cv_consent(application=app, candidate_user=seeker, reason="Concurrent revoke")
            return "revoked"
        finally:
            connections.close_all()

    def _do_download():
        connections.close_all()
        try:
            prepare_employer_cv_download(user=owner, application=app, storage=fake_r2)
            return "granted"
        except (DocumentAuthorizationError, ApplicationPermissionError):
            return "denied"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_rev = pool.submit(_do_revoke)
        f_dl = pool.submit(_do_download)
        assert f_rev.result() == "revoked"
        assert f_dl.result() in ("granted", "denied")

    # After concurrent revocation completes, every subsequent download MUST be denied
    with pytest.raises(DocumentAuthorizationError):
        prepare_employer_cv_download(user=owner, application=app, storage=fake_r2)

    # 26 & 27. CV deletion & membership deactivation immediately block future downloads
    job2 = JobPosting.objects.create(
        organization=org,
        created_by=owner,
        updated_by=owner,
        title="Race Job 2",
        slug=f"race-job2-{uuid.uuid4().hex[:6]}",
        description="Second concurrency job.",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=5),
        expires_at=now + timedelta(days=10),
    )
    cv2 = upload_candidate_cv(
        candidate_profile=profile,
        uploaded_file=SimpleUploadedFile("race2.pdf", VALID_PDF_BYTES, content_type="application/pdf"),
        storage=storage,
        scanner=_CleanScanner(),
    )
    app2 = submit_application(candidate_user=seeker, job=job2, document=cv2, cv_consent_accepted=True)

    delete_candidate_cv(candidate_profile=profile, document_id=cv2.id, storage=storage)
    with pytest.raises(DocumentAuthorizationError):
        prepare_employer_cv_download(user=owner, application=app2, storage=fake_r2)

    EmployerMembership.objects.filter(user=owner, organization=org).update(is_active=False)
    with pytest.raises(ApplicationPermissionError):
        prepare_employer_cv_download(user=owner, application=app2, storage=fake_r2)

