"""Phase 6.4.2 security remediation tests: lock order, concurrency, CSRF, throttling, streaming, lifecycle & VIEWER privacy."""
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections, transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User, UserRole
from apps.applications.constants import (
    ApplicationStatus,
    ConsentEventType,
    DocumentAccessResult,
    InterviewMode,
    OfferStatus,
)
from apps.applications.models import (
    ApplicationDocument,
    ApplicationDocumentConsent,
    DocumentAccessLog,
)
from apps.applications.services import (
    create_offer_draft,
    issue_offer,
    prepare_employer_cv_download,
    revoke_cv_consent,
    schedule_interview,
    submit_application,
    transition_application_status,
    update_interview,
)
from apps.applications.state_machine import (
    ApplicationPermissionError,
    DocumentAuthorizationError,
)
from apps.applications.test_employer_api import (
    STRONG_PASSWORD,
    VALID_PDF_BYTES,
    _CleanScanner,
    _client_for,
    _FakeR2Adapter,
    _make_employer,
    _make_seeker,
)
from apps.applications.throttling import EmployerCvDownloadThrottle
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.jobs.models import JobCategory, JobPosting, JobStatus, WorkplaceType
from apps.jobs.services import archive_job_posting, close_job_posting
from apps.storage.backends import LocalDocumentStorage
from apps.storage.models import DocumentStatus
from apps.storage.services import delete_candidate_cv, upload_candidate_cv


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


def _create_full_scenario(tmp_path, suffix: str = ""):
    tag = suffix or uuid.uuid4().hex[:6]
    storage = LocalDocumentStorage(root=tmp_path)
    cat = JobCategory.objects.create(name=f"Eng {tag}", slug=f"eng-{tag}")
    org = EmployerOrganization.objects.create(
        name=f"Org {tag}",
        slug=f"org-{tag}",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    owner = _make_employer(f"owner-{tag}@example.com", org, role=MembershipRole.OWNER)
    admin = _make_employer(f"admin-{tag}@example.com", org, role=MembershipRole.ADMIN)
    recruiter = _make_employer(f"recruiter-{tag}@example.com", org, role=MembershipRole.RECRUITER)
    viewer = _make_employer(f"viewer-{tag}@example.com", org, role=MembershipRole.VIEWER)
    now = timezone.now()
    job = JobPosting.objects.create(
        organization=org,
        created_by=owner,
        updated_by=owner,
        title=f"Engineer {tag}",
        slug=f"engineer-{tag}",
        description="Build reliable Nepal marketplace backend systems.",
        category=cat,
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=10),
        expires_at=now + timedelta(days=20),
    )
    seeker, profile = _make_seeker(f"seeker-{tag}@example.com", f"Seeker {tag}")
    cv = upload_candidate_cv(
        candidate_profile=profile,
        uploaded_file=SimpleUploadedFile('my "cv"\r\n.pdf', VALID_PDF_BYTES, content_type="application/pdf"),
        storage=storage,
        scanner=_CleanScanner(),
    )
    app = submit_application(
        candidate_user=seeker,
        job=job,
        document=cv,
        cv_consent_accepted=True,
    )
    return {
        "storage": storage,
        "org": org,
        "owner": owner,
        "admin": admin,
        "recruiter": recruiter,
        "viewer": viewer,
        "job": job,
        "seeker": seeker,
        "profile": profile,
        "cv": cv,
        "app": app,
    }


# ---------------------------------------------------------------------------
# 1. FINDING-02: REJECTED Application & Job Lifecycle Allowlist
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_rejected_application_immediately_denies_cv_download_and_preserves_records(tmp_path):
    env = _create_full_scenario(tmp_path)
    app = env["app"]
    cv_url = reverse("employer-application-cv-download", kwargs={"application_id": app.id})
    fake_r2 = _FakeR2Adapter()

    # Reject application
    transition_application_status(
        application=app,
        to_status=ApplicationStatus.REJECTED,
        actor=env["recruiter"],
        reason="Does not meet required PostgreSQL experience.",
    )

    # Employer CV download immediately denied with 403 + DENIED log
    with patch("apps.applications.services.get_document_storage", return_value=fake_r2):
        resp = _client_for(env["owner"]).post(cv_url)
    assert resp.status_code == 403
    assert len(fake_r2.calls) == 0

    denied_log = DocumentAccessLog.objects.filter(
        application=app, access_result=DocumentAccessResult.DENIED
    ).first()
    assert denied_log is not None
    assert denied_log.denial_reason == "APPLICATION_REJECTED"

    # Application, history, GRANTED consent, and CandidateDocument remain preserved
    app.refresh_from_db()
    assert app.status == ApplicationStatus.REJECTED
    assert app.status_history.count() == 2
    assert ApplicationDocumentConsent.objects.filter(
        application=app, event_type=ConsentEventType.GRANTED
    ).count() == 1
    env["cv"].refresh_from_db()
    assert env["cv"].status == DocumentStatus.ACTIVE


@pytest.mark.django_db
def test_job_lifecycle_allowlist_for_cv_authorization(tmp_path):
    env = _create_full_scenario(tmp_path)
    fake_r2 = _FakeR2Adapter()

    for allowed_status in (JobStatus.PUBLISHED, JobStatus.PAUSED, JobStatus.CLOSED, JobStatus.EXPIRED):
        JobPosting.objects.filter(pk=env["job"].pk).update(status=allowed_status)
        artifact = prepare_employer_cv_download(
            user=env["owner"], application=env["app"], storage=fake_r2
        )
        assert artifact.signed_url is not None

    for denied_status in (JobStatus.DRAFT, JobStatus.PENDING_REVIEW, JobStatus.REJECTED, JobStatus.ARCHIVED):
        JobPosting.objects.filter(pk=env["job"].pk).update(status=denied_status)
        with pytest.raises(DocumentAuthorizationError):
            prepare_employer_cv_download(
                user=env["owner"], application=env["app"], storage=fake_r2
            )


# ---------------------------------------------------------------------------
# 2. FINDING-06: Block Offer Operations on ARCHIVED Jobs
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_archived_job_blocks_offer_create_issue_and_withdraw_preserving_history(tmp_path):
    env = _create_full_scenario(tmp_path)
    app = env["app"]
    transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=env["owner"]
    )
    draft_offer = create_offer_draft(application=app, actor=env["owner"], salary_amount=150000)
    issued_offer = create_offer_draft(application=app, actor=env["owner"], salary_amount=160000)
    issued_offer = issue_offer(offer=issued_offer, actor=env["owner"])

    # Close then archive the job
    owner_membership = EmployerMembership.objects.get(user=env["owner"], organization=env["org"])
    close_job_posting(job=env["job"], actor=env["owner"], reason="Filled")
    archive_job_posting(job=env["job"], actor=env["owner"], membership=owner_membership)

    c_owner = _client_for(env["owner"])
    offers_url = reverse("employer-application-offers", kwargs={"application_id": app.id})
    issue_url = reverse("employer-offer-issue", kwargs={"offer_id": draft_offer.id})
    withdraw_url = reverse("employer-offer-withdraw", kwargs={"offer_id": issued_offer.id})

    assert c_owner.post(offers_url, {"salary_amount": 170000}, format="json").status_code == 400
    assert c_owner.post(issue_url).status_code == 400
    assert c_owner.post(withdraw_url, {"reason": "Archived job test"}, format="json").status_code == 400

    # Historical offer records preserved unchanged
    draft_offer.refresh_from_db()
    issued_offer.refresh_from_db()
    assert draft_offer.status == OfferStatus.DRAFT
    assert issued_offer.status == OfferStatus.ISSUED


# ---------------------------------------------------------------------------
# 3. FINDING-07: VIEWER Privacy Restrictions
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_viewer_cannot_see_internal_interview_feedback_or_rejection_reasons(tmp_path):
    env = _create_full_scenario(tmp_path)
    app = env["app"]
    start = timezone.now() + timedelta(days=2)
    interview = schedule_interview(
        application=app,
        organizer=env["recruiter"],
        stage_name="Architecture Screen",
        scheduled_start=start,
        scheduled_end=start + timedelta(hours=1),
        mode=InterviewMode.VIDEO,
    )
    update_interview(
        interview=interview,
        actor=env["recruiter"],
        data={"internal_feedback": "SECRET_INTERVIEW_NOTES_123"},
    )
    transition_application_status(
        application=app,
        to_status=ApplicationStatus.REJECTED,
        actor=env["recruiter"],
        reason="SECRET_REJECTION_REASON_456",
    )

    detail_url = reverse("employer-application-detail", kwargs={"application_id": app.id})
    interviews_url = reverse("employer-application-interviews", kwargs={"application_id": app.id})

    # VIEWER: no internal_feedback, no rejection_reason, no rejection reason in history
    c_viewer = _client_for(env["viewer"])
    r_detail = c_viewer.get(detail_url)
    assert r_detail.status_code == 200
    assert r_detail.data["status"] == ApplicationStatus.REJECTED
    assert "rejection_reason" not in r_detail.data
    assert "SECRET_REJECTION_REASON_456" not in str(r_detail.data)
    assert "SECRET_INTERVIEW_NOTES_123" not in str(r_detail.data)
    assert r_detail.data["interviews"][0]["stage_name"] == "Architecture Screen"
    assert "internal_feedback" not in r_detail.data["interviews"][0]

    r_ints = c_viewer.get(interviews_url)
    assert r_ints.status_code == 200
    assert "internal_feedback" not in r_ints.data[0]
    assert "SECRET_INTERVIEW_NOTES_123" not in str(r_ints.data)

    # OWNER, ADMIN, RECRUITER still see both fields
    for role_user in (env["owner"], env["admin"], env["recruiter"]):
        resp = _client_for(role_user).get(detail_url)
        assert resp.status_code == 200
        assert resp.data["rejection_reason"] == "SECRET_REJECTION_REASON_456"
        assert resp.data["interviews"][0]["internal_feedback"] == "SECRET_INTERVIEW_NOTES_123"


# ---------------------------------------------------------------------------
# 4. FINDING-05: Real Session-Based CSRF Enforcement
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_real_session_csrf_enforcement_on_employer_endpoints(tmp_path):
    env = _create_full_scenario(tmp_path)
    csrf_client = APIClient(enforce_csrf_checks=True)

    # Bootstrap CSRF token & log in through the real Django session login endpoint
    csrf_resp = csrf_client.get(reverse("auth-csrf"))
    assert csrf_resp.status_code == 200
    csrf_token = csrf_resp.data["csrfToken"]

    login_resp = csrf_client.post(
        reverse("auth-login"),
        {"email": env["owner"].email, "password": STRONG_PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert login_resp.status_code == 200
    # Session login rotates CSRF token; read the fresh csrftoken cookie
    active_csrf = csrf_client.cookies["csrftoken"].value

    cv_url = reverse("employer-application-cv-download", kwargs={"application_id": env["app"].id})
    trans_url = reverse("employer-application-transition", kwargs={"application_id": env["app"].id})
    fake_r2 = _FakeR2Adapter()

    # Without CSRF token -> 403 Forbidden
    assert csrf_client.post(cv_url).status_code == 403
    assert csrf_client.post(
        trans_url, {"to_status": ApplicationStatus.UNDER_REVIEW}, format="json"
    ).status_code == 403

    # With valid CSRF token -> 200 OK
    with patch("apps.applications.services.get_document_storage", return_value=fake_r2):
        ok_cv = csrf_client.post(cv_url, HTTP_X_CSRFTOKEN=active_csrf)
    assert ok_cv.status_code == 200
    assert ok_cv.data["expires_in"] == 90

    ok_trans = csrf_client.post(
        trans_url,
        {"to_status": ApplicationStatus.UNDER_REVIEW},
        format="json",
        HTTP_X_CSRFTOKEN=active_csrf,
    )
    assert ok_trans.status_code == 200
    assert ok_trans.data["status"] == ApplicationStatus.UNDER_REVIEW


# ---------------------------------------------------------------------------
# 5. FINDING-05: Throttling (429) & Redis/Cache Outage Fail-Closed (503)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_employer_cv_download_throttling_429_and_cache_outage_fails_closed_503(tmp_path):
    env = _create_full_scenario(tmp_path)
    cv_url = reverse("employer-application-cv-download", kwargs={"application_id": env["app"].id})
    fake_r2 = _FakeR2Adapter()
    client = _client_for(env["owner"])

    # Controlled rate of 2/hour -> first 2 succeed, 3rd returns 429
    with patch.object(EmployerCvDownloadThrottle, "get_rate", return_value="2/hour"):
        with patch("apps.applications.services.get_document_storage", return_value=fake_r2):
            assert client.post(cv_url).status_code == 200
            assert client.post(cv_url).status_code == 200
            throttled = client.post(cv_url)
            assert throttled.status_code == 429

    # Simulated Redis/cache outage -> fails closed with 503 (zero signed URL issued)
    calls_before = len(fake_r2.calls)
    with patch.object(cache, "get", side_effect=ConnectionError("redis-down")):
        with patch("apps.applications.services.get_document_storage", return_value=fake_r2):
            outage_resp = client.post(cv_url)
    assert outage_resp.status_code == 503
    assert len(fake_r2.calls) == calls_before


# ---------------------------------------------------------------------------
# 6. FINDING-05: Local Storage FileResponse Streaming
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_local_storage_file_response_streaming_and_missing_file_error(tmp_path):
    env = _create_full_scenario(tmp_path)
    cv_url = reverse("employer-application-cv-download", kwargs={"application_id": env["app"].id})

    with patch("apps.applications.services.get_document_storage", return_value=env["storage"]):
        # Authorized OWNER streams exact PDF bytes with strict security headers
        resp = _client_for(env["owner"]).post(cv_url)
        assert resp.status_code == 200
        body = b"".join(resp.streaming_content)
        assert body == VALID_PDF_BYTES
        assert "attachment;" in resp["Content-Disposition"]
        assert "no-store" in resp["Cache-Control"]
        assert resp["X-Content-Type-Options"] == "nosniff"
        assert DocumentAccessLog.objects.filter(
            application=env["app"], access_result=DocumentAccessResult.GRANTED
        ).count() == 1

        # VIEWER receives 403 and zero file bytes
        r_viewer = _client_for(env["viewer"]).post(cv_url)
        assert r_viewer.status_code == 403
        assert VALID_PDF_BYTES not in r_viewer.content

        # Missing underlying local file -> 503 without leaking filesystem path or creating GRANTED log
        env["storage"].delete_object(key=env["cv"].storage_key)
        r_missing = _client_for(env["owner"]).post(cv_url)
        assert r_missing.status_code == 503
        assert str(tmp_path) not in str(r_missing.data)
        assert DocumentAccessLog.objects.filter(
            application=env["app"], access_result=DocumentAccessResult.GRANTED
        ).count() == 1


# ---------------------------------------------------------------------------
# 7. FINDING-01, 03, 04: Six Genuine PostgreSQL Concurrency Tests (Barrier-Synchronized)
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "race_kind",
    [
        "cv_deletion",
        "cv_replacement",
        "consent_revocation",
        "membership_deactivation",
        "job_archival",
        "org_rejection",
    ],
)
def test_postgresql_genuine_concurrency_races_have_zero_deadlocks(tmp_path, race_kind):
    env = _create_full_scenario(tmp_path, suffix=f"{race_kind[:8]}-{uuid.uuid4().hex[:4]}")
    fake_r2 = _FakeR2Adapter()
    barrier = threading.Barrier(2, timeout=15)

    # For job_archival, close the job first so archive_job_posting is valid
    if race_kind == "job_archival":
        close_job_posting(job=env["job"], actor=env["owner"], reason="Closing before archive race")

    def _run_download() -> str:
        connections.close_all()
        try:
            barrier.wait()
            prepare_employer_cv_download(user=env["owner"], application=env["app"], storage=fake_r2)
            return "granted"
        except (DocumentAuthorizationError, ApplicationPermissionError):
            return "denied"
        finally:
            connections.close_all()

    def _run_mutation() -> str:
        connections.close_all()
        try:
            barrier.wait()
            if race_kind == "cv_deletion":
                delete_candidate_cv(
                    candidate_profile=env["profile"],
                    document_id=env["cv"].id,
                    storage=env["storage"],
                )
            elif race_kind == "cv_replacement":
                new_file = SimpleUploadedFile("v2.pdf", VALID_PDF_BYTES + b"%v2", content_type="application/pdf")
                upload_candidate_cv(
                    candidate_profile=env["profile"],
                    uploaded_file=new_file,
                    replace_document_id=env["cv"].id,
                    storage=env["storage"],
                    scanner=_CleanScanner(),
                )
            elif race_kind == "consent_revocation":
                revoke_cv_consent(
                    application=env["app"],
                    candidate_user=env["seeker"],
                    reason="Concurrent revoke",
                )
            elif race_kind == "membership_deactivation":
                with transaction.atomic():
                    mem = EmployerMembership.objects.select_for_update().get(
                        user=env["owner"], organization=env["org"]
                    )
                    mem.is_active = False
                    mem.save(update_fields=["is_active", "updated_at"])
            elif race_kind == "job_archival":
                mem = EmployerMembership.objects.get(user=env["owner"], organization=env["org"])
                archive_job_posting(job=env["job"], actor=env["owner"], membership=mem)
            elif race_kind == "org_rejection":
                with transaction.atomic():
                    org_row = EmployerOrganization.objects.select_for_update().get(pk=env["org"].pk)
                    org_row.verification_status = OrganizationVerificationStatus.REJECTED
                    org_row.save(update_fields=["verification_status", "updated_at"])
            return "mutated"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_dl = pool.submit(_run_download)
        f_mut = pool.submit(_run_mutation)
        dl_res = f_dl.result(timeout=15)
        mut_res = f_mut.result(timeout=15)

    assert mut_res == "mutated"
    assert dl_res in ("granted", "denied")

    # After mutation commits, every subsequent download MUST fail closed
    with pytest.raises((DocumentAuthorizationError, ApplicationPermissionError)):
        prepare_employer_cv_download(user=env["owner"], application=env["app"], storage=fake_r2)

    # For CV replacement, verify replacement CV was never substituted onto existing application
    if race_kind == "cv_replacement":
        app_doc = ApplicationDocument.objects.get(application=env["app"])
        assert app_doc.consent_revoked is True
        assert app_doc.source_document_id == env["cv"].id

