"""Comprehensive tests for Phase 6.7.2 transactional outbox, Brevo adapter, concurrency, and privacy."""
from __future__ import annotations

import io
import json
import threading
import urllib.error
from datetime import datetime, timedelta, timezone as dt_timezone
from email.message import Message
from unittest.mock import MagicMock, patch

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.applications.constants import (
    ApplicationStatus,
    InterviewMode,
    InterviewStatus,
    OutboxEventStatus,
    OutboxEventType,
)
from apps.applications.models import (
    ApplicationOffer,
    ApplicationOutboxEvent,
    JobApplication,
)
from apps.applications.services import (
    cancel_interview,
    create_offer_draft,
    issue_offer,
    respond_to_offer,
    revoke_cv_consent,
    schedule_interview,
    submit_application,
    transition_application_status,
    update_interview,
    withdraw_application,
    withdraw_offer,
)
from apps.candidates.models import JobSeekerProfile
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.jobs.models import JobCategory, JobPosting, JobStatus, WorkplaceType
from apps.notifications.models import (
    BrevoWebhookEvent,
    EmailSuppression,
    EmailSuppressionClearanceAudit,
    NotificationDelivery,
    NotificationDeliveryStatus,
    NotificationPreference,
    ProviderDeliveryStatus,
    SoftBounceEvent,
    SuppressionReason,
    WebhookEventType,
    WebhookProcessingStatus,
)
from apps.notifications.outbox import (
    claim_due_outbox_events,
    drain_application_outbox,
    generate_claim_token,
    process_claimed_outbox_event,
)
from apps.notifications.suppression import (
    build_brevo_event_key,
    clear_email_suppression,
    get_active_suppression,
    hash_email_address,
    record_confirmed_delivery,
    record_permanent_suppression,
    record_soft_bounce,
)
from apps.notifications.services import (
    EmailConfigurationError,
    EmailSendResult,
    EmailSuppressedError,
    PermanentEmailError,
    RetryableEmailError,
    _parse_retry_after,
    send_password_reset_email,
    send_transactional_email,
    send_verification_email,
)
from apps.notifications.tasks import drain_application_outbox_task
from apps.storage.models import CandidateDocument, DocumentStatus, ScanStatus


def _create_user(email: str, role: str, *, full_name: str = "Test User", verified: bool = True, active: bool = True) -> User:
    user = User.objects.create_user(
        email=email,
        password="StrongPassword!123",
        role=role,
        full_name=full_name,
        is_email_verified=verified,
        is_active=active,
    )
    return user


def _build_marketplace_fixture(suffix: str = "1"):
    candidate_user = _create_user(f"cand{suffix}@example.com", UserRole.JOB_SEEKER, full_name="Aarav Sharma")
    profile = JobSeekerProfile.objects.create(user=candidate_user, headline="Backend Engineer")
    doc = CandidateDocument.objects.create(
        candidate_profile=profile,
        original_filename="secret-resume.pdf",
        file_extension="pdf",
        mime_type="application/pdf",
        file_size_bytes=2048,
        sha256_checksum="a" * 64,
        storage_key=f"private/cvs/{candidate_user.id}/secret.pdf",
        storage_backend="local",
        status=DocumentStatus.ACTIVE,
        scan_status=ScanStatus.CLEAN,
        is_primary=True,
    )

    owner = _create_user(f"owner{suffix}@org.com", UserRole.EMPLOYER, full_name="Owner One")
    recruiter = _create_user(f"recruiter{suffix}@org.com", UserRole.EMPLOYER, full_name="Recruiter One")
    viewer = _create_user(f"viewer{suffix}@org.com", UserRole.EMPLOYER, full_name="Viewer One")
    unverified_admin = _create_user(
        f"unver{suffix}@org.com", UserRole.EMPLOYER, full_name="Unverified Admin", verified=False
    )
    other_org_owner = _create_user(f"other{suffix}@otherorg.com", UserRole.EMPLOYER, full_name="Other Owner")

    org = EmployerOrganization.objects.create(
        name=f"Himalaya Tech {suffix}",
        slug=f"himalaya-tech-{suffix}",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    other_org = EmployerOrganization.objects.create(
        name=f"Other Corp {suffix}",
        slug=f"other-corp-{suffix}",
        verification_status=OrganizationVerificationStatus.VERIFIED,
    )
    EmployerMembership.objects.create(
        user=owner, organization=org, role=MembershipRole.OWNER, is_active=True
    )
    EmployerMembership.objects.create(
        user=recruiter, organization=org, role=MembershipRole.RECRUITER, is_active=True
    )
    EmployerMembership.objects.create(
        user=viewer, organization=org, role=MembershipRole.VIEWER, is_active=True
    )
    EmployerMembership.objects.create(
        user=unverified_admin, organization=org, role=MembershipRole.ADMIN, is_active=True
    )
    EmployerMembership.objects.create(
        user=other_org_owner,
        organization=other_org,
        role=MembershipRole.OWNER,
        is_active=True,
    )

    category, _ = JobCategory.objects.get_or_create(
        slug=f"engineering-{suffix}",
        defaults={"name": f"Engineering {suffix}", "is_active": True},
    )
    now = timezone.now()
    job = JobPosting.objects.create(
        organization=org,
        created_by=owner,
        updated_by=owner,
        category=category,
        title=f"Senior Django Engineer {suffix}",
        slug=f"senior-django-engineer-{suffix}",
        description="Build reliable Nepal marketplace APIs.",
        workplace_type=WorkplaceType.REMOTE,
        status=JobStatus.PUBLISHED,
        published_at=now,
        application_deadline=now + timedelta(days=14),
        expires_at=now + timedelta(days=30),
    )
    return {
        "candidate": candidate_user,
        "profile": profile,
        "doc": doc,
        "owner": owner,
        "recruiter": recruiter,
        "viewer": viewer,
        "unverified_admin": unverified_admin,
        "other_org_owner": other_org_owner,
        "org": org,
        "job": job,
    }


@pytest.mark.django_db
def test_brevo_adapter_parses_201_and_classifies_errors(settings) -> None:
    settings.EMAIL_DELIVERY_BACKEND = "brevo"
    settings.BREVO_API_KEY = "test-brevo-key"
    settings.BREVO_TIMEOUT_SECONDS = 5

    # 1. HTTP 201 success -> captures messageId
    mock_resp = MagicMock()
    mock_resp.status = 201
    mock_resp.read.return_value = b'{"messageId": "<msg-12345@brevo.com>"}'
    mock_resp.__enter__.return_value = mock_resp
    with patch("apps.notifications.services.urllib_request.urlopen", return_value=mock_resp):
        res = send_transactional_email(
            recipient_email="user@example.com",
            recipient_name="User",
            subject="Hello",
            html_content="<p>Hi</p>",
            text_content="Hi",
            delivery_id="deliv-1",
            tags=["test_tag"],
        )
    assert res == EmailSendResult(provider_message_id="<msg-12345@brevo.com>", backend="brevo")

    # 2. HTTP 429 with Retry-After -> RetryableEmailError honoring Retry-After
    hdrs = Message()
    hdrs["Retry-After"] = "90"
    err_429 = urllib.error.HTTPError("https://api.brevo.com", 429, "Too Many", hdrs, None)
    with patch("apps.notifications.services.urllib_request.urlopen", side_effect=err_429):
        with pytest.raises(RetryableEmailError) as exc_info:
            send_transactional_email(
                recipient_email="u@example.com",
                recipient_name="U",
                subject="S",
                html_content="<p>x</p>",
                text_content="x",
            )
    assert exc_info.value.error_code == "BREVO_RATE_LIMITED"
    assert exc_info.value.retry_after_seconds == 90

    # 3. HTTP 503 -> RetryableEmailError
    err_503 = urllib.error.HTTPError("https://api.brevo.com", 503, "Unavailable", Message(), None)
    with patch("apps.notifications.services.urllib_request.urlopen", side_effect=err_503):
        with pytest.raises(RetryableEmailError) as exc_503:
            send_transactional_email(
                recipient_email="u@example.com",
                recipient_name="U",
                subject="S",
                html_content="<p>x</p>",
                text_content="x",
            )
    assert exc_503.value.error_code == "BREVO_HTTP_503"

    # 4. TimeoutError -> RetryableEmailError(uncertain=True)
    with patch("apps.notifications.services.urllib_request.urlopen", side_effect=TimeoutError("timed out")):
        with pytest.raises(RetryableEmailError) as exc_to:
            send_transactional_email(
                recipient_email="u@example.com",
                recipient_name="U",
                subject="S",
                html_content="<p>x</p>",
                text_content="x",
            )
    assert exc_to.value.uncertain is True
    assert exc_to.value.error_code == "BREVO_TIMEOUT_UNCERTAIN"

    # 5. HTTP 400 -> PermanentEmailError
    err_400 = urllib.error.HTTPError("https://api.brevo.com", 400, "Bad Request", Message(), None)
    with patch("apps.notifications.services.urllib_request.urlopen", side_effect=err_400):
        with pytest.raises(PermanentEmailError) as exc_400:
            send_transactional_email(
                recipient_email="u@example.com",
                recipient_name="U",
                subject="S",
                html_content="<p>x</p>",
                text_content="x",
            )
    assert exc_400.value.error_code == "BREVO_HTTP_400"

    # 6. HTTP 401 and missing API key -> EmailConfigurationError (never silently falls back to console)
    err_401 = urllib.error.HTTPError("https://api.brevo.com", 401, "Unauthorized", Message(), None)
    with patch("apps.notifications.services.urllib_request.urlopen", side_effect=err_401):
        with pytest.raises(EmailConfigurationError):
            send_transactional_email(
                recipient_email="u@example.com",
                recipient_name="U",
                subject="S",
                html_content="<p>x</p>",
                text_content="x",
            )

    settings.BREVO_API_KEY = ""
    with pytest.raises(EmailConfigurationError) as exc_cfg:
        send_transactional_email(
            recipient_email="u@example.com",
            recipient_name="U",
            subject="S",
            html_content="<p>x</p>",
            text_content="x",
        )
    assert exc_cfg.value.error_code == "BREVO_CONFIG_MISSING"


@pytest.mark.django_db
def test_application_submission_recipients_preferences_and_privacy(settings) -> None:
    fx = _build_marketplace_fixture("sub")
    # Recruiter disables employer new-application emails; Owner keeps default (True)
    NotificationPreference.objects.create(user=fx["recruiter"], email_new_applications=False)

    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=fx["doc"],
        cv_consent_accepted=True,
        cover_letter="Sensitive cover letter text",
    )

    sent_calls: list[dict[str, object]] = []

    def fake_send(**kwargs):
        sent_calls.append(kwargs)
        return EmailSendResult(provider_message_id=f"brevo-{len(sent_calls)}", backend="brevo")

    with patch("apps.notifications.outbox.send_transactional_email", side_effect=fake_send):
        counts = drain_application_outbox(batch_size=20)

    assert counts["sent"] == 2  # CV_CONSENT_GRANTED (no-op) + APPLICATION_SUBMITTED
    recipients = {c["recipient_email"] for c in sent_calls}
    # Candidate + Owner received email; Viewer, Unverified Admin, Other Org, and opted-out Recruiter did NOT
    assert recipients == {fx["candidate"].email, fx["owner"].email}
    assert fx["viewer"].email not in recipients
    assert fx["unverified_admin"].email not in recipients
    assert fx["other_org_owner"].email not in recipients
    assert fx["recruiter"].email not in recipients

    # Opted-out recruiter delivery recorded as SKIPPED
    rec_deliv = NotificationDelivery.objects.get(recipient_user=fx["recruiter"])
    assert rec_deliv.status == NotificationDeliveryStatus.SKIPPED
    assert rec_deliv.error_code == "PREFERENCE_DISABLED"

    # Privacy check: no CV filename, storage key, or signed URL in any email
    for call in sent_calls:
        body = f"{call['html_content']}\n{call['text_content']}"
        assert "secret-resume.pdf" not in body
        assert "private/cvs/" not in body
        assert "Sensitive cover letter" not in body
        assert f"/applications/{app.id}" in body


@pytest.mark.django_db
def test_draft_offer_withdrawal_and_internal_interview_edits_never_email_candidate() -> None:
    fx = _build_marketplace_fixture("priv")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=fx["doc"],
        cv_consent_accepted=True,
    )
    transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=fx["owner"]
    )

    # 1. Draft offer withdrawal emits NO OFFER_WITHDRAWN event
    draft_offer = create_offer_draft(application=app, actor=fx["owner"], salary_amount=120000)
    withdraw_offer(offer=draft_offer, actor=fx["owner"], reason="Internal draft cancelled")
    assert not ApplicationOutboxEvent.objects.filter(
        application=app, event_type=OutboxEventType.OFFER_WITHDRAWN
    ).exists()

    # Defense-in-depth: even if an OFFER_WITHDRAWN event existed for a DRAFT offer, consumer sends 0 emails
    forged_event = ApplicationOutboxEvent.objects.create(
        application=app,
        event_type=OutboxEventType.OFFER_WITHDRAWN,
        dedupe_key=f"forged-draft:{draft_offer.id}",
        payload={"application_id": str(app.id), "offer_id": str(draft_offer.id)},
    )
    with patch("apps.notifications.outbox.send_transactional_email") as mock_send:
        forged_token = generate_claim_token("test-forged")
        claimed = claim_due_outbox_events(batch_size=50, worker_id=forged_token)
        assert forged_event.id in claimed
        process_claimed_outbox_event(forged_event.id, expected_worker_id=forged_token)
        forged_event.refresh_from_db()
        assert forged_event.status == OutboxEventStatus.SENT
        assert not NotificationDelivery.objects.filter(outbox_event=forged_event).exists()
        mock_send.assert_not_called()

    # 2. Internal-only interview edit emits NO INTERVIEW_UPDATED event
    start = timezone.now() + timedelta(days=2)
    interview = schedule_interview(
        application=app,
        organizer=fx["owner"],
        stage_name="Technical Round 1",
        scheduled_start=start,
        scheduled_end=start + timedelta(hours=1),
        mode=InterviewMode.VIDEO,
        timezone_name="Asia/Kathmandu",
    )
    update_interview(
        interview=interview,
        actor=fx["owner"],
        data={"internal_feedback": "TOP SECRET INTERVIEWER NOTES", "outcome": "YES"},
    )
    assert not ApplicationOutboxEvent.objects.filter(
        application=app, event_type=OutboxEventType.INTERVIEW_UPDATED
    ).exists()

    # Candidate-visible interview reschedule DOES emit and formats in Asia/Kathmandu without internal_feedback
    update_interview(
        interview=interview,
        actor=fx["owner"],
        data={
            "scheduled_start": start + timedelta(hours=2),
            "scheduled_end": start + timedelta(hours=3),
            "status": InterviewStatus.RESCHEDULED,
        },
    )
    upd_event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.INTERVIEW_UPDATED
    )
    captured: list[dict[str, object]] = []
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        side_effect=lambda **kw: (captured.append(kw), EmailSendResult("m1", "brevo"))[1],
    ):
        upd_token = generate_claim_token("test-upd")
        claimed_ids = claim_due_outbox_events(batch_size=50, worker_id=upd_token)
        assert upd_event.id in claimed_ids
        process_claimed_outbox_event(upd_event.id, expected_worker_id=upd_token)
    assert len(captured) == 1
    assert captured[0]["recipient_email"] == fx["candidate"].email
    assert "Asia/Kathmandu" in str(captured[0]["text_content"])
    assert "TOP SECRET INTERVIEWER NOTES" not in str(captured[0]["html_content"])


@pytest.mark.django_db
def test_partial_multi_recipient_retry_and_dead_letter_exhaustion(settings) -> None:
    settings.OUTBOX_MAX_ATTEMPTS = 2
    fx = _build_marketplace_fixture("retry")
    # Add a second owner so APPLICATION_SUBMITTED has 3 recipients (candidate, owner, recruiter)
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=fx["doc"],
        cv_consent_accepted=True,
    )
    event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )

    attempts_by_email: dict[str, int] = {}

    def flaky_send(**kwargs):
        email = kwargs["recipient_email"]
        attempts_by_email[email] = attempts_by_email.get(email, 0) + 1
        if email == fx["recruiter"].email and attempts_by_email[email] == 1:
            raise RetryableEmailError("Rate limited", error_code="BREVO_RATE_LIMITED", retry_after_seconds=30)
        return EmailSendResult(provider_message_id=f"msg-{email}", backend="brevo")

    with patch("apps.notifications.outbox.send_transactional_email", side_effect=flaky_send):
        drain_application_outbox(batch_size=10)

    event.refresh_from_db()
    assert event.status == OutboxEventStatus.PENDING
    assert event.next_attempt_at is not None
    assert attempts_by_email[fx["candidate"].email] == 1
    assert attempts_by_email[fx["owner"].email] == 1
    assert attempts_by_email[fx["recruiter"].email] == 1

    # Make due and re-drain: candidate & owner MUST NOT be emailed again!
    event.next_attempt_at = timezone.now() - timedelta(seconds=1)
    event.save(update_fields=["next_attempt_at"])
    with patch("apps.notifications.outbox.send_transactional_email", side_effect=flaky_send):
        drain_application_outbox(batch_size=10)

    event.refresh_from_db()
    assert event.status == OutboxEventStatus.SENT
    assert attempts_by_email[fx["candidate"].email] == 1
    assert attempts_by_email[fx["owner"].email] == 1
    assert attempts_by_email[fx["recruiter"].email] == 2

    # Permanent error routes straight to DEAD_LETTER
    transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=fx["owner"]
    )
    perm_event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_STATUS_CHANGED
    )
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        side_effect=PermanentEmailError("Invalid address", error_code="BREVO_HTTP_400"),
    ):
        drain_application_outbox(batch_size=10)
    perm_event.refresh_from_db()
    assert perm_event.status == OutboxEventStatus.DEAD_LETTER


@pytest.mark.django_db
def test_expired_lease_recovery_and_health_command() -> None:
    fx = _build_marketplace_fixture("lease")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=fx["doc"],
        cv_consent_accepted=True,
    )
    event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )
    # Simulate worker crash leaving event in PROCESSING with expired lease
    event.status = OutboxEventStatus.PROCESSING
    event.locked_at = timezone.now() - timedelta(minutes=10)
    event.lease_expires_at = timezone.now() - timedelta(minutes=5)
    event.locked_by = "crashed-worker-1"
    event.attempts = 1
    event.save()

    out = io.StringIO()
    call_command("outbox_health", as_json=True, stdout=out)
    health = json.loads(out.getvalue())
    assert health["outbox"]["expired_lease_count"] == 1
    assert fx["candidate"].email not in out.getvalue()

    with patch(
        "apps.notifications.outbox.send_transactional_email",
        return_value=EmailSendResult("recovered-1", "brevo"),
    ):
        res = drain_application_outbox_task()
    assert res["sent"] >= 1
    event.refresh_from_db()
    assert event.status == OutboxEventStatus.SENT
    assert event.attempts == 2


@pytest.mark.django_db
def test_html_escaping_and_offer_role_isolation() -> None:
    fx = _build_marketplace_fixture("xss")
    fx["job"].title = '<script>alert("xss")</script> Engineer'
    fx["job"].save(update_fields=["title"])

    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=fx["doc"],
        cv_consent_accepted=True,
    )
    transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=fx["owner"]
    )
    offer = create_offer_draft(application=app, actor=fx["owner"], salary_amount=150000)
    issue_offer(offer=offer, actor=fx["owner"])
    respond_to_offer(offer=offer, candidate_user=fx["candidate"], accept=True)

    # Drain only the OFFER_ACCEPTED event
    offer_acc_event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.OFFER_ACCEPTED
    )
    captured: list[dict[str, object]] = []
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        side_effect=lambda **kw: (captured.append(kw), EmailSendResult("o1", "brevo"))[1],
    ):
        offer_token = generate_claim_token("test-offer")
        claimed_ids = claim_due_outbox_events(batch_size=50, worker_id=offer_token)
        assert offer_acc_event.id in claimed_ids
        process_claimed_outbox_event(offer_acc_event.id, expected_worker_id=offer_token)

    recipients = {c["recipient_email"] for c in captured}
    # OFFER_ACCEPTED notifies candidate + OWNER/ADMIN only (NOT recruiter or viewer)
    assert recipients == {fx["candidate"].email, fx["owner"].email}
    assert fx["recruiter"].email not in recipients
    assert fx["viewer"].email not in recipients
    # Verify HTML escaping
    for call in captured:
        assert "<script>" not in str(call["html_content"])
        assert "&lt;script&gt;" in str(call["html_content"])


@pytest.mark.django_db(transaction=True)
def test_concurrent_workers_skip_locked_claim_disjoint_events() -> None:
    """Real PostgreSQL barrier-synchronized test proving two workers claim disjoint outbox rows."""
    fx1 = _build_marketplace_fixture("conc1")
    fx2 = _build_marketplace_fixture("conc2")
    submit_application(candidate_user=fx1["candidate"], job=fx1["job"], document=None, cv_consent_accepted=False)
    submit_application(candidate_user=fx2["candidate"], job=fx2["job"], document=None, cv_consent_accepted=False)

    barrier = threading.Barrier(2)
    claimed_by_worker: dict[str, list] = {}
    errors: list[Exception] = []

    def worker(name: str) -> None:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            claimed_by_worker[name] = claim_due_outbox_events(batch_size=1, worker_id=name)
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    t1 = threading.Thread(target=worker, args=("worker-A",))
    t2 = threading.Thread(target=worker, args=("worker-B",))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert not errors
    ids_a = set(claimed_by_worker["worker-A"])
    ids_b = set(claimed_by_worker["worker-B"])
    assert len(ids_a) == 1
    assert len(ids_b) == 1
    assert ids_a.isdisjoint(ids_b)


@pytest.mark.django_db
def test_rollback_leaves_no_outbox_events_and_broker_outage_is_safe() -> None:
    fx = _build_marketplace_fixture("rb")
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            submit_application(
                candidate_user=fx["candidate"],
                job=fx["job"],
                document=fx["doc"],
                cv_consent_accepted=True,
            )
            raise RuntimeError("Simulated rollback")

    assert ApplicationOutboxEvent.objects.count() == 0

    # Broker outage during on_commit wake-up nudge must not fail submission
    with patch(
        "apps.notifications.tasks.drain_application_outbox_task.delay",
        side_effect=ConnectionError("Redis down"),
    ):
        app = submit_application(
            candidate_user=fx["candidate"],
            job=fx["job"],
            document=fx["doc"],
            cv_consent_accepted=True,
        )
    assert JobApplication.objects.filter(id=app.id).exists()
    assert ApplicationOutboxEvent.objects.filter(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    ).exists()


@pytest.mark.django_db
def test_lease_ownership_fencing_blocks_stale_worker_success_and_failure_overwrite() -> None:
    """FINDING-6721-01: Stale worker cannot overwrite newer worker's lease or status."""
    fx = _build_marketplace_fixture("fence")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )

    # Worker A claims event, then stalls until lease expires
    claimed_a = claim_due_outbox_events(batch_size=1, worker_id="worker-A")
    assert claimed_a == [event.id]
    event.refresh_from_db()
    event.lease_expires_at = timezone.now() - timedelta(seconds=5)
    event.save(update_fields=["lease_expires_at"])

    # Worker B reclaims the same event with a new ownership token
    claimed_b = claim_due_outbox_events(batch_size=1, worker_id="worker-B")
    assert claimed_b == [event.id]
    event.refresh_from_db()
    assert event.locked_by == "worker-B"
    assert event.attempts == 2

    # 1. Stale Worker A resumes before dispatch -> rejected immediately as LEASE_LOST
    with patch("apps.notifications.outbox.send_transactional_email") as mock_send:
        outcome = process_claimed_outbox_event(event.id, expected_worker_id="worker-A")
    assert outcome == "LEASE_LOST"
    mock_send.assert_not_called()

    # 2. Simulate Worker A losing lease mid-flight (during Brevo call) on both success & failure
    def hijack_lease_during_send(**kwargs):
        ApplicationOutboxEvent.objects.filter(pk=event.id).update(
            locked_by="worker-C",
            lease_expires_at=timezone.now() + timedelta(seconds=180),
            attempts=3,
        )
        return EmailSendResult("stale-msg", "brevo")

    with patch("apps.notifications.outbox.send_transactional_email", side_effect=hijack_lease_during_send):
        stale_success_outcome = process_claimed_outbox_event(event.id, expected_worker_id="worker-B")
    assert stale_success_outcome == "LEASE_LOST"
    event.refresh_from_db()
    assert event.status == OutboxEventStatus.PROCESSING
    assert event.locked_by == "worker-C"
    assert event.attempts == 3

    def hijack_lease_and_fail(**kwargs):
        ApplicationOutboxEvent.objects.filter(pk=event.id).update(
            locked_by="worker-D",
            lease_expires_at=timezone.now() + timedelta(seconds=180),
            attempts=4,
        )
        raise PermanentEmailError("Stale permanent failure", error_code="BREVO_HTTP_400")

    NotificationDelivery.objects.filter(outbox_event=event).delete()
    with patch("apps.notifications.outbox.send_transactional_email", side_effect=hijack_lease_and_fail):
        stale_fail_outcome = process_claimed_outbox_event(event.id, expected_worker_id="worker-C")
    assert stale_fail_outcome == "LEASE_LOST"
    event.refresh_from_db()
    assert event.status == OutboxEventStatus.PROCESSING
    assert event.locked_by == "worker-D"
    assert event.attempts == 4


@pytest.mark.django_db
def test_brevo_configuration_failure_pauses_without_dead_letter_and_recovers(settings) -> None:
    """FINDING-6721-02: Missing/invalid Brevo key pauses batch with backoff and recovers once fixed."""
    settings.EMAIL_DELIVERY_BACKEND = "brevo"
    settings.BREVO_API_KEY = ""
    settings.OUTBOX_MAX_ATTEMPTS = 5

    fx1 = _build_marketplace_fixture("cfg1")
    fx2 = _build_marketplace_fixture("cfg2")
    app1 = submit_application(candidate_user=fx1["candidate"], job=fx1["job"], document=None, cv_consent_accepted=False)
    app2 = submit_application(candidate_user=fx2["candidate"], job=fx2["job"], document=None, cv_consent_accepted=False)
    ev1 = ApplicationOutboxEvent.objects.get(application=app1, event_type=OutboxEventType.APPLICATION_SUBMITTED)
    ev2 = ApplicationOutboxEvent.objects.get(application=app2, event_type=OutboxEventType.APPLICATION_SUBMITTED)

    counts = drain_application_outbox(batch_size=15)
    assert counts["config_paused"] == 1
    assert counts["dead_letter"] == 0
    assert counts["claimed"] == 1

    ev1.refresh_from_db()
    ev2.refresh_from_db()
    assert ev1.status == OutboxEventStatus.PENDING
    assert ev1.next_attempt_at is not None
    assert "BREVO_CONFIG_MISSING" in ev1.last_error
    # Event 2 was never touched because drain paused immediately on config failure
    assert ev2.status == OutboxEventStatus.PENDING
    assert ev2.attempts == 0

    # Fix API key and make ev1 due -> automatic recovery of both events
    settings.BREVO_API_KEY = "valid-rotated-key"
    ev1.next_attempt_at = timezone.now() - timedelta(seconds=1)
    ev1.save(update_fields=["next_attempt_at"])

    mock_resp = MagicMock()
    mock_resp.status = 201
    mock_resp.read.return_value = b'{"messageId": "<recovered@brevo.com>"}'
    mock_resp.__enter__.return_value = mock_resp
    with patch("apps.notifications.services.urllib_request.urlopen", return_value=mock_resp):
        recovered = drain_application_outbox(batch_size=15)
    assert recovered["sent"] == 2
    ev1.refresh_from_db()
    ev2.refresh_from_db()
    assert ev1.status == OutboxEventStatus.SENT
    assert ev2.status == OutboxEventStatus.SENT


@pytest.mark.django_db
def test_legacy_null_lease_processing_event_is_recovered() -> None:
    """FINDING-6721-03: Legacy PROCESSING row with lease_expires_at=None is automatically reclaimed."""
    fx = _build_marketplace_fixture("legacy")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )
    event.status = OutboxEventStatus.PROCESSING
    event.lease_expires_at = None
    event.locked_at = None
    event.locked_by = ""
    event.save(update_fields=["status", "lease_expires_at", "locked_at", "locked_by"])

    with patch(
        "apps.notifications.outbox.send_transactional_email",
        return_value=EmailSendResult("legacy-recovered", "brevo"),
    ):
        counts = drain_application_outbox(batch_size=5)
    assert counts["sent"] == 1
    event.refresh_from_db()
    assert event.status == OutboxEventStatus.SENT


@pytest.mark.django_db
def test_rejected_organization_receives_no_delayed_employer_notifications() -> None:
    """FINDING-6721-04: Organization rejected before drain receives zero employer notifications."""
    fx = _build_marketplace_fixture("rejorg")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    # Organization is rejected by superadmin after application submission but before outbox drain
    fx["org"].verification_status = OrganizationVerificationStatus.REJECTED
    fx["org"].save(update_fields=["verification_status"])

    sent_emails: list[str] = []
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        side_effect=lambda **kw: (sent_emails.append(kw["recipient_email"]), EmailSendResult("r1", "brevo"))[1],
    ):
        drain_application_outbox(batch_size=10)

    # Candidate still gets submission receipt; rejected org members get nothing
    assert sent_emails == [fx["candidate"].email]
    assert fx["owner"].email not in sent_emails
    assert fx["recruiter"].email not in sent_emails


def test_retry_after_parses_delta_seconds_http_date_past_and_malformed() -> None:
    """FINDING-6721-05: RFC 9110 Retry-After supports both delta-seconds and HTTP-date safely."""
    fixed_now = datetime(2026, 10, 21, 7, 25, 0, tzinfo=dt_timezone.utc)
    assert _parse_retry_after("90", now=fixed_now) == 90
    assert _parse_retry_after("1", now=fixed_now) == 5  # bounded minimum
    assert _parse_retry_after("99999", now=fixed_now) == 3600  # bounded maximum
    assert _parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT", now=fixed_now) == 180
    assert _parse_retry_after("Wed, 21 Oct 2026 07:20:00 GMT", now=fixed_now) == 5  # past date clamped
    assert _parse_retry_after("not-a-valid-header", now=fixed_now) is None
    assert _parse_retry_after("-30", now=fixed_now) is None
    assert _parse_retry_after("", now=fixed_now) is None


@pytest.mark.django_db
def test_mixed_permanent_and_retryable_recipient_does_not_resend_failed_recipient(settings) -> None:
    """FINDING-6721-06: Permanently FAILED recipient is skipped when another recipient triggers retry."""
    settings.OUTBOX_MAX_ATTEMPTS = 3
    fx = _build_marketplace_fixture("mix")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )

    calls_by_email: dict[str, int] = {}

    def mixed_send(**kwargs):
        email = kwargs["recipient_email"]
        calls_by_email[email] = calls_by_email.get(email, 0) + 1
        if email == fx["owner"].email:
            raise PermanentEmailError("Invalid mailbox", error_code="BREVO_HTTP_400")
        if email == fx["recruiter"].email and calls_by_email[email] == 1:
            raise RetryableEmailError("Rate limited", error_code="BREVO_RATE_LIMITED", retry_after_seconds=30)
        return EmailSendResult(f"ok-{email}", "brevo")

    with patch("apps.notifications.outbox.send_transactional_email", side_effect=mixed_send):
        drain_application_outbox(batch_size=5)

    event.refresh_from_db()
    assert event.status == OutboxEventStatus.PENDING
    assert calls_by_email == {
        fx["candidate"].email: 1,
        fx["owner"].email: 1,
        fx["recruiter"].email: 1,
    }

    # Retry: candidate (SENT) and owner (FAILED) MUST NOT be called again; recruiter succeeds
    event.next_attempt_at = timezone.now() - timedelta(seconds=1)
    event.save(update_fields=["next_attempt_at"])
    with patch("apps.notifications.outbox.send_transactional_email", side_effect=mixed_send):
        drain_application_outbox(batch_size=5)

    assert calls_by_email[fx["candidate"].email] == 1
    assert calls_by_email[fx["owner"].email] == 1  # permanently FAILED not resubmitted!
    assert calls_by_email[fx["recruiter"].email] == 2
    event.refresh_from_db()
    # Parent event transitions to DEAD_LETTER so permanent failure of owner remains visible to ops
    assert event.status == OutboxEventStatus.DEAD_LETTER
    assert NotificationDelivery.objects.get(outbox_event=event, recipient_user=fx["owner"]).status == NotificationDeliveryStatus.FAILED
    assert NotificationDelivery.objects.get(outbox_event=event, recipient_user=fx["recruiter"]).status == NotificationDeliveryStatus.SENT


@pytest.mark.django_db
def test_expired_lease_without_reclaim_blocks_all_state_mutations() -> None:
    """Tests 1, 2 & 5: An expired lease with NO second worker cannot finalize SENT, PENDING retry, CONFIG_PAUSED, or DEAD_LETTER."""
    import uuid as _uuid

    fx = _build_marketplace_fixture("exp_noreclaim")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )

    def _run_midflight_expiry(side_effect_exc: Exception | None) -> None:
        # Reset event to PENDING and claim fresh with full UUID token
        ApplicationOutboxEvent.objects.filter(pk=event.id).update(
            status=OutboxEventStatus.PENDING,
            locked_by="",
            locked_at=None,
            lease_expires_at=None,
            next_attempt_at=None,
            last_error="",
            attempts=0,
        )
        NotificationDelivery.objects.filter(outbox_event=event).delete()
        token = generate_claim_token("worker-solo")
        claimed = claim_due_outbox_events(batch_size=1, worker_id=token)
        assert claimed == [event.id]
        expired_at = timezone.now() - timedelta(seconds=1)

        def expire_during_send(**kwargs):
            # Expire Worker A's lease while NO other worker reclaims the row
            ApplicationOutboxEvent.objects.filter(pk=event.id).update(lease_expires_at=expired_at)
            if side_effect_exc is not None:
                raise side_effect_exc
            return EmailSendResult("mid-exp", "brevo")

        with patch("apps.notifications.outbox.send_transactional_email", side_effect=expire_during_send):
            outcome = process_claimed_outbox_event(event.id, expected_worker_id=token)

        assert outcome == "LEASE_LOST"
        event.refresh_from_db()
        # Event remains untouched in PROCESSING with original token & expired lease (NOT mutated!)
        assert event.status == OutboxEventStatus.PROCESSING
        assert event.locked_by == token
        assert event.next_attempt_at is None
        assert event.processed_at is None

    # 1. Success path (SENT) blocked on expired lease without reclaim
    _run_midflight_expiry(None)
    # 2. Retryable error path (PENDING retry scheduling) blocked on expired lease without reclaim
    _run_midflight_expiry(RetryableEmailError("429", error_code="BREVO_RATE_LIMITED", retry_after_seconds=30))
    # 3. Configuration error path (CONFIG_PAUSED) blocked on expired lease without reclaim
    _run_midflight_expiry(EmailConfigurationError("401", error_code="BREVO_AUTH_401"))
    # 4. Permanent error path (DEAD_LETTER) blocked on expired lease without reclaim
    _run_midflight_expiry(PermanentEmailError("400", error_code="BREVO_HTTP_400"))


def test_full_uuid_claim_token_generation_is_unique_and_untruncated() -> None:
    """Test 4: Claim tokens contain a full canonical 36-char UUID4 and are unique per claim."""
    import uuid as _uuid

    t1 = generate_claim_token("celery:worker-1")
    t2 = generate_claim_token("celery:worker-1")
    assert t1 != t2
    assert len(t1) <= 128
    # Extract trailing canonical 36-char UUID4
    uuid_part_1 = t1.rsplit(":", 1)[-1]
    uuid_part_2 = t2.rsplit(":", 1)[-1]
    assert len(uuid_part_1) == 36
    assert len(uuid_part_2) == 36
    parsed_1 = _uuid.UUID(uuid_part_1)
    parsed_2 = _uuid.UUID(uuid_part_2)
    assert parsed_1.version == 4
    assert parsed_2.version == 4
    assert parsed_1 != parsed_2

    # Even with an oversized worker prefix, full 36-char UUID is never truncated
    long_token = generate_claim_token("x" * 200)
    assert len(long_token) == 128
    assert _uuid.UUID(long_token.rsplit(":", 1)[-1]).version == 4


@pytest.mark.django_db
def test_mandatory_claim_token_enforcement_all_seven_scenarios() -> None:
    """FINDING-6723-01: Missing, None, empty, whitespace, blank persisted, and mismatched tokens all fail closed."""
    fx = _build_marketplace_fixture("mandtok")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )

    valid_token = generate_claim_token("worker-valid")
    claimed = claim_due_outbox_events(batch_size=1, worker_id=valid_token)
    assert claimed == [event.id]

    with patch("apps.notifications.outbox.send_transactional_email") as mock_send:
        # Test 1 — Missing required keyword-only argument fails at Python boundary with TypeError
        with pytest.raises(TypeError):
            process_claimed_outbox_event(event.id)  # type: ignore[call-arg]

        # Test 2 — Explicit None fails closed
        assert process_claimed_outbox_event(event.id, expected_worker_id=None) == "LEASE_LOST"  # type: ignore[arg-type]

        # Test 3 — Empty string fails closed
        assert process_claimed_outbox_event(event.id, expected_worker_id="") == "LEASE_LOST"

        # Test 4 — Whitespace-only string fails closed
        assert process_claimed_outbox_event(event.id, expected_worker_id="   \t\n ") == "LEASE_LOST"

        # Test 6 — Mismatched claim token fails closed
        wrong_token = generate_claim_token("worker-other")
        assert process_claimed_outbox_event(event.id, expected_worker_id=wrong_token) == "LEASE_LOST"

        mock_send.assert_not_called()

    event.refresh_from_db()
    assert event.status == OutboxEventStatus.PROCESSING
    assert event.locked_by == valid_token

    # Test 5 — Blank persisted locked_by fails closed even with a valid-looking token
    ApplicationOutboxEvent.objects.filter(pk=event.id).update(locked_by="")
    with patch("apps.notifications.outbox.send_transactional_email") as mock_send:
        assert process_claimed_outbox_event(event.id, expected_worker_id=valid_token) == "LEASE_LOST"
        assert process_claimed_outbox_event(event.id, expected_worker_id="") == "LEASE_LOST"
        mock_send.assert_not_called()
    event.refresh_from_db()
    assert event.status == OutboxEventStatus.PROCESSING
    assert event.locked_by == ""

    # Test 7 — Valid real claim + matching token succeeds normally
    ApplicationOutboxEvent.objects.filter(pk=event.id).update(
        status=OutboxEventStatus.PENDING,
        locked_by="",
        lease_expires_at=None,
    )
    fresh_token = generate_claim_token("worker-real")
    reclaimed = claim_due_outbox_events(batch_size=1, worker_id=fresh_token)
    assert reclaimed == [event.id]
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        return_value=EmailSendResult("valid-ok", "brevo"),
    ) as mock_send:
        outcome = process_claimed_outbox_event(event.id, expected_worker_id=fresh_token)
    assert outcome == OutboxEventStatus.SENT
    assert mock_send.call_count >= 1
    event.refresh_from_db()
    assert event.status == OutboxEventStatus.SENT


@pytest.mark.django_db
def test_candidate_optional_preferences_evaluated_at_dispatch_and_mandatory_unaffected() -> None:
    """Decision 1: Candidate opt-out suppresses routine status updates at dispatch time, never mandatory emails."""
    fx = _build_marketplace_fixture("prefcand")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=fx["owner"]
    )
    start = timezone.now() + timedelta(days=3)
    schedule_interview(
        application=app,
        organizer=fx["owner"],
        stage_name="System Design",
        scheduled_start=start,
        scheduled_end=start + timedelta(hours=1),
        mode=InterviewMode.VIDEO,
        timezone_name="Asia/Kathmandu",
    )

    # Opt out AFTER outbox events were already created (must be evaluated at dispatch time!)
    NotificationPreference.objects.create(
        user=fx["candidate"],
        email_application_updates=False,
        email_new_applications=False,
    )

    sent_templates: list[str] = []
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        side_effect=lambda **kw: (sent_templates.extend(kw.get("tags") or []), EmailSendResult("p1", "brevo"))[1],
    ):
        drain_application_outbox(batch_size=15)

    # Mandatory candidate submission receipt & interview scheduled STILL sent; optional status update SKIPPED
    assert "application_submitted_candidate" in sent_templates
    assert "interview_scheduled" in sent_templates
    assert "application_status_changed" not in sent_templates

    status_event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_STATUS_CHANGED
    )
    status_delivery = NotificationDelivery.objects.get(
        outbox_event=status_event, recipient_user=fx["candidate"]
    )
    assert status_delivery.status == NotificationDeliveryStatus.SKIPPED
    assert status_delivery.error_code == "PREFERENCE_DISABLED"

    # Accepted deliveries also record provider_status=ACCEPTED
    sub_event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )
    sub_delivery = NotificationDelivery.objects.get(
        outbox_event=sub_event, recipient_user=fx["candidate"]
    )
    assert sub_delivery.status == NotificationDeliveryStatus.SENT
    assert sub_delivery.provider_status == ProviderDeliveryStatus.ACCEPTED


@pytest.mark.django_db
def test_hard_bounce_and_spam_suppression_block_even_mandatory_notifications_without_retries() -> None:
    """Decision 2: Active hard-bounce/spam suppression blocks ALL emails including mandatory categories."""
    fx = _build_marketplace_fixture("supp")
    # Suppress candidate email using mixed case and whitespace to verify normalization
    record_permanent_suppression(
        email=f"  {fx['candidate'].email.upper()}  ",
        reason=SuppressionReason.SPAM_COMPLAINT,
        user=fx["candidate"],
    )
    assert get_active_suppression(fx["candidate"].email) is not None

    # Also hard-bounce suppress employer owner
    record_permanent_suppression(
        email=fx["owner"].email,
        reason=SuppressionReason.HARD_BOUNCE,
        user=fx["owner"],
    )

    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=fx["owner"]
    )
    offer = create_offer_draft(application=app, actor=fx["owner"], salary_amount=200000)
    issue_offer(offer=offer, actor=fx["owner"])

    sent_emails: list[str] = []
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        side_effect=lambda **kw: (sent_emails.append(kw["recipient_email"]), EmailSendResult("s1", "brevo"))[1],
    ):
        drain_application_outbox(batch_size=15)

    # Neither suppressed candidate (even for mandatory receipt + formal offer!) nor suppressed owner received email
    assert fx["candidate"].email not in sent_emails
    assert fx["owner"].email not in sent_emails
    # Unsuppressed recruiter still received employer alert
    assert fx["recruiter"].email in sent_emails

    # Suppressed deliveries are marked SUPPRESSED (distinct from SENT/SKIPPED/FAILED), no retry loop
    offer_event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.OFFER_ISSUED
    )
    offer_event.refresh_from_db()
    assert offer_event.status == OutboxEventStatus.SENT  # completed cleanly without retry storm
    offer_deliv = NotificationDelivery.objects.get(
        outbox_event=offer_event, recipient_user=fx["candidate"]
    )
    assert offer_deliv.status == NotificationDeliveryStatus.SUPPRESSED
    assert offer_deliv.error_code == "SUPPRESSED_SPAM_COMPLAINT"
    assert offer_deliv.sent_at is None

    # Health command reports active suppression & suppressed delivery cleanly without PII
    out = io.StringIO()
    call_command("outbox_health", as_json=True, stdout=out)
    health = json.loads(out.getvalue())
    assert health["suppressions"]["active_count"] == 2
    assert health["deliveries_24h"]["suppressed"] >= 2
    assert "pending_count" in health["webhooks"]
    assert "dead_letter_count" in health["webhooks"]
    assert health["suppressions"]["by_reason"]["spam_complaint"] >= 1
    assert health["suppressions"]["by_reason"]["hard_bounce"] >= 1
    assert fx["candidate"].email not in out.getvalue()


@pytest.mark.django_db
def test_soft_bounce_threshold_delivery_reset_and_superadmin_clearance() -> None:
    """Decision 3: 3 soft bounces in 7 days activate temporary suppression; delivery resets counter; clearance is superadmin-only."""
    addr = "softbounce@example.com"
    t0 = timezone.now() - timedelta(days=6)

    # 1st and 2nd soft bounces do NOT activate suppression
    s1 = record_soft_bounce(email=addr, occurred_at=t0)
    assert s1.is_active is False
    assert s1.soft_bounce_count == 1

    s2 = record_soft_bounce(email=addr, occurred_at=t0 + timedelta(days=1))
    assert s2.is_active is False
    assert s2.soft_bounce_count == 2

    # Confirmed delivery resets soft-bounce counter
    record_confirmed_delivery(email=addr)
    s2.refresh_from_db()
    assert s2.soft_bounce_count == 0
    assert s2.is_active is False

    # 3 soft bounces within 7 days trigger temporary suppression
    record_soft_bounce(email=addr, occurred_at=t0 + timedelta(days=2))
    record_soft_bounce(email=addr, occurred_at=t0 + timedelta(days=3))
    s3 = record_soft_bounce(email=addr, occurred_at=t0 + timedelta(days=4))
    assert s3.is_active is True
    assert s3.reason == SuppressionReason.REPEATED_SOFT_BOUNCE
    assert s3.review_after is not None

    # Non-superuser cannot clear suppression
    regular_user = _create_user("regular@example.com", UserRole.EMPLOYER)
    with pytest.raises(PermissionDenied):
        clear_email_suppression(suppression=s3, admin_user=regular_user, reason="Trying unauthorized clear")

    # Superadmin clearance requires >=5-char reason and records audit fields
    superadmin = User.objects.create_superuser(
        email="superadmin@gantav.com",
        password="SuperStrongPassword!123",
        full_name="Super Admin",
    )
    with pytest.raises(ValidationError):
        clear_email_suppression(suppression=s3, admin_user=superadmin, reason="no")

    cleared = clear_email_suppression(
        suppression=s3,
        admin_user=superadmin,
        reason="Mailbox quota issue resolved and verified with user.",
    )
    assert cleared.is_active is False
    assert cleared.cleared_by_id == superadmin.id
    assert cleared.cleared_at is not None
    assert cleared.soft_bounce_count == 0


@pytest.mark.django_db
def test_brevo_webhook_inbox_idempotency_validation_and_privacy() -> None:
    """BrevoWebhookEvent enforces DB uniqueness on deterministic SHA-256 key and stores no raw payload/email."""
    now = timezone.now()
    key1 = build_brevo_event_key(
        provider_message_id="<msg-abc@brevo.com>",
        event_type=WebhookEventType.HARD_BOUNCE,
        recipient_email="  User@Example.COM ",
        provider_event_at=now,
    )
    key2 = build_brevo_event_key(
        provider_message_id="msg-abc@brevo.com",
        event_type="hard_bounce",
        recipient_email="user@example.com",
        provider_event_at=now,
    )
    assert key1 == key2
    assert len(key1) == 64

    # Malformed / incomplete inputs rejected cleanly
    with pytest.raises(ValidationError):
        build_brevo_event_key(
            provider_message_id="",
            event_type=WebhookEventType.DELIVERED,
            recipient_email="user@example.com",
            provider_event_at=now,
        )
    with pytest.raises(ValidationError):
        build_brevo_event_key(
            provider_message_id="msg-1",
            event_type="UNKNOWN_EVENT",
            recipient_email="user@example.com",
            provider_event_at=now,
        )
    with pytest.raises(ValidationError):
        build_brevo_event_key(
            provider_message_id="msg-1",
            event_type=WebhookEventType.DELIVERED,
            recipient_email="user@example.com",
            provider_event_at=datetime(2026, 5, 1, 12, 0),  # naive datetime rejected
        )

    # PostgreSQL enforces UNIQUE(provider_event_key)
    BrevoWebhookEvent.objects.create(
        provider_event_key=key1,
        provider_message_id="msg-abc@brevo.com",
        event_type=WebhookEventType.HARD_BOUNCE,
        recipient_email_hash=hash_email_address("user@example.com"),
        provider_event_at=now,
        reason_code="550_user_unknown",
    )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            BrevoWebhookEvent.objects.create(
                provider_event_key=key1,
                provider_message_id="msg-abc@brevo.com",
                event_type=WebhookEventType.HARD_BOUNCE,
                recipient_email_hash=hash_email_address("user@example.com"),
                provider_event_at=now,
            )

    # Confirm no raw payload, raw email, or auth header fields exist on the model
    field_names = {f.name for f in BrevoWebhookEvent._meta.get_fields()}
    assert "raw_payload" not in field_names
    assert "payload" not in field_names
    assert "email" not in field_names
    assert "authorization" not in field_names


@pytest.mark.django_db
def test_central_suppression_blocks_verification_and_password_reset_emails(settings) -> None:
    """FINDING-67321-01: Centralized send_transactional_email guard blocks verification & password reset emails."""
    from apps.accounts.services import (
        _dispatch_password_reset_email_safe,
        _dispatch_verification_email_safe,
    )

    settings.EMAIL_DELIVERY_BACKEND = "brevo"
    settings.BREVO_API_KEY = "test-key"

    suppressed_user = _create_user("suppressed-acct@example.com", UserRole.JOB_SEEKER, verified=False)
    normal_user = _create_user("normal-acct@example.com", UserRole.JOB_SEEKER, verified=False)
    record_permanent_suppression(
        email=suppressed_user.email,
        reason=SuppressionReason.HARD_BOUNCE,
        user=suppressed_user,
    )

    with patch("apps.notifications.services.urllib_request.urlopen") as mock_http:
        # Direct service calls fail closed with EmailSuppressedError (including mixed case/whitespace)
        with pytest.raises(EmailSuppressedError) as exc_ver:
            send_verification_email(
                recipient_email=f"  {suppressed_user.email.upper()}  ",
                recipient_name="Test",
                raw_token="tok-1",
            )
        assert exc_ver.value.suppression_reason == SuppressionReason.HARD_BOUNCE

        with pytest.raises(EmailSuppressedError):
            send_password_reset_email(
                recipient_email=suppressed_user.email,
                recipient_name="Test",
                raw_token="tok-2",
            )

        # Account safe dispatchers absorb EmailSuppressedError without raising (anti-enumeration preserved)
        _dispatch_verification_email_safe(suppressed_user, "tok-3")
        _dispatch_password_reset_email_safe(suppressed_user, "tok-4")
        mock_http.assert_not_called()

    # Unsuppressed user still sends normally
    mock_resp = MagicMock()
    mock_resp.status = 201
    mock_resp.read.return_value = b'{"messageId": "<ok@brevo.com>"}'
    mock_resp.__enter__.return_value = mock_resp
    with patch("apps.notifications.services.urllib_request.urlopen", return_value=mock_resp) as mock_http:
        send_verification_email(
            recipient_email=normal_user.email,
            recipient_name="Normal",
            raw_token="tok-ok",
        )
        send_password_reset_email(
            recipient_email=normal_user.email,
            recipient_name="Normal",
            raw_token="tok-ok2",
        )
        assert mock_http.call_count == 2


@pytest.mark.django_db
def test_true_rolling_seven_day_soft_bounce_window_and_duplicate_event_protection() -> None:
    """FINDING-67321-03: Day 0, Day 6, Day 8, Day 9 follows true rolling 7-day window; duplicates do not double-count."""
    addr = "rolling@example.com"
    day0 = datetime(2026, 6, 1, 10, 0, tzinfo=dt_timezone.utc)

    # Day 0 -> 1 bounce (not suppressed)
    s = record_soft_bounce(email=addr, occurred_at=day0, provider_event_key="sb-day0")
    assert s.soft_bounce_count == 1 and s.is_active is False

    # Duplicate event key -> still 1 bounce
    s = record_soft_bounce(email=addr, occurred_at=day0, provider_event_key="sb-day0")
    assert s.soft_bounce_count == 1 and s.is_active is False

    # Day 6 -> 2 bounces in [Day -1, Day 6] (not suppressed)
    s = record_soft_bounce(email=addr, occurred_at=day0 + timedelta(days=6), provider_event_key="sb-day6")
    assert s.soft_bounce_count == 2 and s.is_active is False

    # Day 8 -> Day 0 aged out (>7d); Day 6 & Day 8 remain -> count=2 (not suppressed)
    s = record_soft_bounce(email=addr, occurred_at=day0 + timedelta(days=8), provider_event_key="sb-day8")
    assert s.soft_bounce_count == 2 and s.is_active is False

    # Day 9 -> Day 6, Day 8, Day 9 all within 7 days -> count=3 -> SUPPRESSED!
    s = record_soft_bounce(email=addr, occurred_at=day0 + timedelta(days=9), provider_event_key="sb-day9")
    assert s.soft_bounce_count == 3
    assert s.is_active is True
    assert s.reason == SuppressionReason.REPEATED_SOFT_BOUNCE

    # Confirmed delivery resets soft-bounce history, but NEVER clears permanent suppression
    perm_addr = "perm-never-cleared@example.com"
    record_permanent_suppression(email=perm_addr, reason=SuppressionReason.HARD_BOUNCE)
    record_confirmed_delivery(email=perm_addr)
    perm_obj = EmailSuppression.objects.get(email=perm_addr)
    assert perm_obj.is_active is True
    assert perm_obj.reason == SuppressionReason.HARD_BOUNCE


@pytest.mark.django_db
def test_postgresql_lowercase_check_constraint_rejects_mixed_case_bulk_and_sql() -> None:
    """FINDING-67321-04: PostgreSQL CheckConstraint blocks mixed-case emails via bulk_create and update."""
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            EmailSuppression.objects.bulk_create([EmailSuppression(email="MixedCase@Example.com")])

    obj = EmailSuppression.objects.create(email="validlower@example.com")
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            EmailSuppression.objects.filter(pk=obj.pk).update(email="UpperCase@Example.com")


@pytest.mark.django_db
def test_repeated_suppression_clearance_preserves_immutable_audit_history() -> None:
    """FINDING-67321-06: Repeated suppression/clearance cycles preserve append-only audit rows."""
    superadmin = User.objects.create_superuser(
        email="audit-super@gantav.com",
        password="SuperStrongPassword!123",
        full_name="Audit Superadmin",
    )
    addr = "repeat-clear@example.com"

    # Cycle 1: HARD_BOUNCE -> clear
    s = record_permanent_suppression(email=addr, reason=SuppressionReason.HARD_BOUNCE)
    clear_email_suppression(suppression=s, admin_user=superadmin, reason="First clearance after DNS fix")

    # Cycle 2: SPAM_COMPLAINT -> clear
    s = record_permanent_suppression(email=addr, reason=SuppressionReason.SPAM_COMPLAINT)
    clear_email_suppression(suppression=s, admin_user=superadmin, reason="Second clearance after user confirmation")

    audits = list(EmailSuppressionClearanceAudit.objects.filter(suppression=s).order_by("cleared_at"))
    assert len(audits) == 2
    assert audits[0].previous_reason == SuppressionReason.HARD_BOUNCE
    assert audits[0].clearance_reason == "First clearance after DNS fix"
    assert audits[1].previous_reason == SuppressionReason.SPAM_COMPLAINT
    assert audits[1].clearance_reason == "Second clearance after user confirmation"

    # Append-only immutability enforced
    with pytest.raises(ValidationError):
        audits[0].clearance_reason = "Tampered"
        audits[0].save()
    with pytest.raises(ValidationError):
        audits[0].delete()


@pytest.mark.django_db(transaction=True)
def test_concurrent_postgresql_initial_soft_bounces_and_permanent_suppression() -> None:
    """FINDING-67321-02: Real PostgreSQL multi-thread barrier test proves zero lost soft-bounce increments."""
    addr = "concurrent-sb@example.com"
    now = timezone.now()
    barrier = threading.Barrier(3)
    errors: list[Exception] = []

    def bounce_worker(idx: int) -> None:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            record_soft_bounce(
                email=addr,
                occurred_at=now + timedelta(seconds=idx),
                provider_event_key=f"conc-sb-{idx}",
            )
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=bounce_worker, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors
    supp = EmailSuppression.objects.get(email=addr)
    assert supp.soft_bounce_count == 3
    assert supp.is_active is True
    assert supp.reason == SuppressionReason.REPEATED_SOFT_BOUNCE
    assert SoftBounceEvent.objects.filter(suppression=supp).count() == 3

    # Concurrent permanent HARD_BOUNCE + SOFT_BOUNCE on brand-new address never downgrades permanent
    race_addr = "concurrent-perm-vs-soft@example.com"
    b2 = threading.Barrier(2)
    errors2: list[Exception] = []

    def perm_worker() -> None:
        connections.close_all()
        try:
            b2.wait(timeout=5)
            record_permanent_suppression(email=race_addr, reason=SuppressionReason.HARD_BOUNCE)
        except Exception as exc:
            errors2.append(exc)
        finally:
            connections.close_all()

    def soft_worker() -> None:
        connections.close_all()
        try:
            b2.wait(timeout=5)
            record_soft_bounce(email=race_addr, provider_event_key="conc-soft-race")
        except Exception as exc:
            errors2.append(exc)
        finally:
            connections.close_all()

    t_perm = threading.Thread(target=perm_worker)
    t_soft = threading.Thread(target=soft_worker)
    t_perm.start()
    t_soft.start()
    t_perm.join(timeout=10)
    t_soft.join(timeout=10)

    assert not errors2
    race_supp = EmailSuppression.objects.get(email=race_addr)
    assert race_supp.is_active is True
    assert race_supp.reason == SuppressionReason.HARD_BOUNCE


@pytest.mark.django_db
def test_preferences_api_rejects_suspended_and_deactivated_accounts(settings) -> None:
    """Phase 6.8.2.1 (FINDING-682-01): Suspended/deactivated accounts cannot read or modify preferences."""
    from django.core.cache import cache
    from rest_framework.test import APIClient

    from apps.accounts.models import AccountStatus

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()

    # Active user succeeds on GET & PATCH
    active_user = _create_user("pref-active-6821@example.com", UserRole.JOB_SEEKER)
    active_client = APIClient()
    active_client.force_authenticate(user=active_user)
    assert active_client.get("/api/v1/notifications/preferences/").status_code == 200
    assert (
        active_client.patch(
            "/api/v1/notifications/preferences/",
            data={"email_application_updates": False},
            format="json",
        ).status_code
        == 200
    )

    # Suspended and deactivated accounts (even with is_active=True & active session) are denied (403)
    for blocked_status in (AccountStatus.SUSPENDED, AccountStatus.DEACTIVATED):
        user = _create_user(f"pref-{blocked_status.lower()}-6821@example.com", UserRole.JOB_SEEKER)
        pref = NotificationPreference.objects.create(
            user=user,
            email_new_applications=True,
            email_application_updates=True,
        )
        user.account_status = blocked_status
        user.save(update_fields=["account_status", "updated_at"])

        client = APIClient()
        client.force_authenticate(user=user)
        assert client.get("/api/v1/notifications/preferences/").status_code == 403
        assert (
            client.patch(
                "/api/v1/notifications/preferences/",
                data={"email_application_updates": False},
                format="json",
            ).status_code
            == 403
        )

        # Denied PATCH must not mutate persisted preference values
        pref.refresh_from_db()
        assert pref.email_application_updates is True
        assert pref.email_new_applications is True


@pytest.mark.django_db
def test_preferences_api_auth_csrf_ownership_and_strict_validation(settings) -> None:
    """Phase 6.7.3.3: Auth, real CSRF, current-user ownership, and strict boolean/field validation."""
    from django.core.cache import cache
    from rest_framework.test import APIClient

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()

    user_a = _create_user("pref-a@example.com", UserRole.JOB_SEEKER)
    user_b = _create_user("pref-b@example.com", UserRole.EMPLOYER)
    superuser = User.objects.create_superuser(
        email="pref-super@gantav.com",
        password="StrongPassword!123",
        full_name="Super",
    )

    # 1-2. Anonymous GET & PATCH rejected
    anon = APIClient()
    assert anon.get("/api/v1/notifications/preferences/").status_code == 403
    assert (
        anon.patch(
            "/api/v1/notifications/preferences/",
            data={"email_application_updates": False},
            format="json",
        ).status_code
        == 403
    )

    # 3-5. Real session login + CSRF enforcement on PATCH
    csrf_client = APIClient(enforce_csrf_checks=True)
    assert csrf_client.login(email=user_a.email, password="StrongPassword!123")
    get_res = csrf_client.get("/api/v1/notifications/preferences/")
    assert get_res.status_code == 200
    assert get_res.json() == {
        "email_new_applications": True,
        "email_application_updates": True,
    }

    # PATCH without CSRF token rejected (403)
    no_csrf_res = csrf_client.patch(
        "/api/v1/notifications/preferences/",
        data={"email_application_updates": False},
        format="json",
    )
    assert no_csrf_res.status_code == 403

    # Bootstrap CSRF token and send valid PATCH
    csrf_bootstrap = csrf_client.get("/api/v1/auth/csrf/")
    csrf_token = csrf_bootstrap.cookies["csrftoken"].value
    ok_patch = csrf_client.patch(
        "/api/v1/notifications/preferences/",
        data={"email_application_updates": False},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert ok_patch.status_code == 200
    assert ok_patch.json() == {
        "email_new_applications": True,
        "email_application_updates": False,
    }
    # Subsequent GET does not reset existing values
    assert csrf_client.get("/api/v1/notifications/preferences/").json() == {
        "email_new_applications": True,
        "email_application_updates": False,
    }

    # 6-9. Ownership & superuser scoping: cannot target another user via body or query
    super_client = APIClient()
    super_client.force_authenticate(user=superuser)
    spoof_res = super_client.patch(
        f"/api/v1/notifications/preferences/?user={user_a.id}",
        data={"email_new_applications": False, "user": str(user_a.id)},
        format="json",
    )
    assert spoof_res.status_code == 400
    assert "user" in spoof_res.json()
    # user_a unchanged
    pref_a = NotificationPreference.objects.get(user=user_a)
    assert pref_a.email_new_applications is True

    # 10-18. Strict boolean & unknown/internal field & empty PATCH validation
    client_b = APIClient()
    client_b.force_authenticate(user=user_b)
    invalid_payloads = [
        {"email_new_applications": "false"},
        {"email_new_applications": "true"},
        {"email_new_applications": 0},
        {"email_new_applications": 1},
        {"email_new_applications": None},
        {"email_application_updates": "0"},
        {"unknown_flag": True},
        {"user_id": str(user_a.id), "email_new_applications": False},
        {"id": "00000000-0000-0000-0000-000000000001"},
        {"created_at": "2026-01-01T00:00:00Z"},
        {},
    ]
    for payload in invalid_payloads:
        res = client_b.patch("/api/v1/notifications/preferences/", data=payload, format="json")
        assert res.status_code == 400, f"Expected 400 for {payload}, got {res.status_code}"

    # Invalid payloads did not partially mutate user_b
    res_b = client_b.get("/api/v1/notifications/preferences/")
    assert res_b.status_code == 200
    assert res_b.json() == {
        "email_new_applications": True,
        "email_application_updates": True,
    }


@pytest.mark.django_db
def test_preferences_api_rate_limiting_per_user(settings) -> None:
    """Phase 6.7.3.3: GET (60/min) and PATCH (20/hour) throttles enforced per authenticated user."""
    from django.core.cache import cache
    from rest_framework.test import APIClient

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()

    user_1 = _create_user("rl-1@example.com", UserRole.JOB_SEEKER)
    user_2 = _create_user("rl-2@example.com", UserRole.JOB_SEEKER)
    c1 = APIClient()
    c1.force_authenticate(user=user_1)
    c2 = APIClient()
    c2.force_authenticate(user=user_2)

    # PATCH limit: 20/hour -> 21st returns 429 for user_1, while user_2 is unaffected
    for i in range(20):
        res = c1.patch(
            "/api/v1/notifications/preferences/",
            data={"email_application_updates": (i % 2 == 0)},
            format="json",
        )
        assert res.status_code == 200
    throttled_patch = c1.patch(
        "/api/v1/notifications/preferences/",
        data={"email_application_updates": True},
        format="json",
    )
    assert throttled_patch.status_code == 429
    # User 2 has independent bucket
    assert (
        c2.patch(
            "/api/v1/notifications/preferences/",
            data={"email_application_updates": False},
            format="json",
        ).status_code
        == 200
    )

    # GET limit: 60/min -> 61st returns 429 for user_2, while user_1 GET bucket is independent
    for _ in range(60):
        assert c2.get("/api/v1/notifications/preferences/").status_code == 200
    assert c2.get("/api/v1/notifications/preferences/").status_code == 429
    assert c1.get("/api/v1/notifications/preferences/").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_concurrent_postgresql_first_time_preference_creation() -> None:
    """Phase 6.7.3.3: Simultaneous first-time GET/PATCH on PostgreSQL creates exactly 1 preference row."""
    from apps.notifications.views import get_or_create_user_preference

    user = _create_user("conc-pref@example.com", UserRole.EMPLOYER)
    barrier = threading.Barrier(4)
    ids: list[str] = []
    errors: list[Exception] = []

    def worker() -> None:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            pref = get_or_create_user_preference(user=user)
            ids.append(str(pref.id))
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors
    assert len(ids) == 4
    assert len(set(ids)) == 1
    assert NotificationPreference.objects.filter(user=user).count() == 1


@pytest.mark.django_db
def test_preferences_api_dispatch_time_outbox_and_suppression_precedence(settings) -> None:
    """Phase 6.7.3.3: API PATCH before drain governs queued events; mandatory & suppression rules preserved."""
    from django.core.cache import cache
    from rest_framework.test import APIClient

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()

    fx = _build_marketplace_fixture("apiint")
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    transition_application_status(
        application=app, to_status=ApplicationStatus.SHORTLISTED, actor=fx["owner"]
    )
    offer = create_offer_draft(application=app, actor=fx["owner"], salary_amount=180000)
    issue_offer(offer=offer, actor=fx["owner"])

    # Owner disables email_new_applications via API AFTER event creation
    owner_client = APIClient()
    owner_client.force_authenticate(user=fx["owner"])
    assert (
        owner_client.patch(
            "/api/v1/notifications/preferences/",
            data={"email_new_applications": False},
            format="json",
        ).status_code
        == 200
    )

    # Candidate disables email_application_updates via API AFTER event creation
    cand_client = APIClient()
    cand_client.force_authenticate(user=fx["candidate"])
    assert (
        cand_client.patch(
            "/api/v1/notifications/preferences/",
            data={"email_application_updates": False},
            format="json",
        ).status_code
        == 200
    )

    # Recruiter is hard-bounce suppressed (suppression overrides default preference=True!)
    record_permanent_suppression(
        email=fx["recruiter"].email,
        reason=SuppressionReason.HARD_BOUNCE,
        user=fx["recruiter"],
    )

    sent_pairs: list[tuple[str, str]] = []
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        side_effect=lambda **kw: (
            sent_pairs.append((kw["recipient_email"], (kw.get("tags") or [""])[0])),
            EmailSendResult("api-ok", "brevo"),
        )[1],
    ):
        drain_application_outbox(batch_size=15)

    # Candidate received mandatory receipt + offer, NOT optional status update
    assert (fx["candidate"].email, "application_submitted_candidate") in sent_pairs
    assert (fx["candidate"].email, "offer_issued") in sent_pairs
    assert (fx["candidate"].email, "application_status_changed") not in sent_pairs
    # Owner opted out of new_applications -> SKIPPED (not sent)
    assert (fx["owner"].email, "application_submitted_employer") not in sent_pairs
    # Recruiter suppressed -> SUPPRESSED (not sent, not mislabeled SKIPPED)
    assert (fx["recruiter"].email, "application_submitted_employer") not in sent_pairs

    sub_event = ApplicationOutboxEvent.objects.get(
        application=app, event_type=OutboxEventType.APPLICATION_SUBMITTED
    )
    assert (
        NotificationDelivery.objects.get(outbox_event=sub_event, recipient_user=fx["owner"]).status
        == NotificationDeliveryStatus.SKIPPED
    )
    assert (
        NotificationDelivery.objects.get(outbox_event=sub_event, recipient_user=fx["recruiter"]).status
        == NotificationDeliveryStatus.SUPPRESSED
    )


# =============================================================================
# Phase 6.7.3.4: Authenticated Brevo Webhooks & Delivery Reconciliation Tests
# =============================================================================


def _create_delivery_for_webhook(
    *,
    recipient: User,
    provider_message_id: str,
    event_type: str = OutboxEventType.APPLICATION_SUBMITTED,
) -> NotificationDelivery:
    """Create a minimal NotificationDelivery linked to an ApplicationOutboxEvent for webhook tests."""
    import uuid

    from apps.notifications.models import NotificationChannel

    fx = _build_marketplace_fixture(uuid.uuid4().hex[:6])
    app = submit_application(
        candidate_user=fx["candidate"],
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )
    outbox_event = ApplicationOutboxEvent.objects.get(
        application=app,
        event_type=OutboxEventType.APPLICATION_SUBMITTED,
    )
    return NotificationDelivery.objects.create(
        outbox_event=outbox_event,
        recipient_user=recipient,
        channel=NotificationChannel.EMAIL,
        template_key="application_submitted_candidate",
        status=NotificationDeliveryStatus.SENT,
        provider_message_id=provider_message_id,
        provider_status=ProviderDeliveryStatus.ACCEPTED,
        sent_at=timezone.now(),
    )


@pytest.mark.django_db
def test_brevo_webhook_auth_fail_closed_session_non_bypass_and_validation(settings) -> None:
    """Verify Bearer auth, fail-closed secret, session non-bypass, CIDR, size, JSON, and 503."""
    import json

    from django.core.cache import cache
    from django.db import DatabaseError
    from rest_framework.test import APIClient

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    settings.BREVO_WEBHOOK_SECRET = "test-brevo-webhook-secret-6734"
    settings.BREVO_WEBHOOK_ALLOWED_CIDRS = []

    client = APIClient()
    now_ts = int(timezone.now().timestamp())
    valid_payload = {
        "event": "delivered",
        "email": "Candidate.One@Example.com",
        "message-id": "<msg-auth-test-001@smtp-relay.mailin.fr>",
        "ts_event": now_ts,
        "reason": "250 OK\r\naccepted",
    }

    # 1. Missing Authorization header -> 401
    res = client.post(
        "/api/v1/webhooks/brevo/",
        data=json.dumps(valid_payload),
        content_type="application/json",
    )
    assert res.status_code == 401

    # 2. Wrong Bearer token -> 401
    res = client.post(
        "/api/v1/webhooks/brevo/",
        data=json.dumps(valid_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer wrong-secret",
    )
    assert res.status_code == 401

    # 3. Malformed Authorization header -> 401
    for bad_auth in ["Basic dXNlcjpwYXNz", "test-brevo-webhook-secret-6734", "Bearer "]:
        res = client.post(
            "/api/v1/webhooks/brevo/",
            data=json.dumps(valid_payload),
            content_type="application/json",
            HTTP_AUTHORIZATION=bad_auth,
        )
        assert res.status_code == 401

    # 4. Fail-closed when BREVO_WEBHOOK_SECRET is unset/blank -> 401
    settings.BREVO_WEBHOOK_SECRET = "   "
    res = client.post(
        "/api/v1/webhooks/brevo/",
        data=json.dumps(valid_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer anything",
    )
    assert res.status_code == 401
    settings.BREVO_WEBHOOK_SECRET = "test-brevo-webhook-secret-6734"

    # 5. Authenticated Django session user WITHOUT Bearer token cannot bypass auth -> 401
    session_user = _create_user("wh-session-user@example.com", UserRole.JOB_SEEKER)
    session_client = APIClient()
    assert session_client.login(email=session_user.email, password="StrongPassword!123")
    res = session_client.post(
        "/api/v1/webhooks/brevo/",
        data=json.dumps(valid_payload),
        content_type="application/json",
    )
    assert res.status_code == 401

    # 6. Optional CIDR allowlist enforcement
    settings.BREVO_WEBHOOK_ALLOWED_CIDRS = ["198.51.100.0/24"]
    res = client.post(
        "/api/v1/webhooks/brevo/",
        data=json.dumps(valid_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
        REMOTE_ADDR="203.0.113.10",
    )
    assert res.status_code == 403
    settings.BREVO_WEBHOOK_ALLOWED_CIDRS = []

    # 7. Non-JSON Content-Type -> 415
    res = client.post(
        "/api/v1/webhooks/brevo/",
        data="event=delivered",
        content_type="application/x-www-form-urlencoded",
        HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
    )
    assert res.status_code == 415

    # 8. Oversized payload (> 64 KB) -> 413
    oversized = json.dumps({"event": "delivered", "padding": "x" * (65 * 1024)})
    res = client.post(
        "/api/v1/webhooks/brevo/",
        data=oversized,
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
    )
    assert res.status_code == 413

    # 9. Invalid JSON & non-object JSON -> 400
    for bad_body in ["{not-json", '["array-not-object"]']:
        res = client.post(
            "/api/v1/webhooks/brevo/",
            data=bad_body,
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
        )
        assert res.status_code == 400

    # 10. Invalid email / missing message-id / missing event -> 400
    for bad_payload in [
        {"email": "user@example.com", "message-id": "<m1>", "ts_event": now_ts},
        {"event": "delivered", "email": "not-an-email", "message-id": "<m1>", "ts_event": now_ts},
        {"event": "delivered", "email": "user@example.com", "ts_event": now_ts},
    ]:
        res = client.post(
            "/api/v1/webhooks/brevo/",
            data=json.dumps(bad_payload),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
        )
        assert res.status_code == 400

    # 11. Unsupported informational events -> 200 ignored, zero inbox rows persisted
    for info_event in ["opened", "click", "request", "unique_opened"]:
        res = client.post(
            "/api/v1/webhooks/brevo/",
            data=json.dumps({"event": info_event, "email": "user@example.com", "ts_event": now_ts}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
        )
        assert res.status_code == 200
        assert res.json() == {"status": "ignored"}
    assert BrevoWebhookEvent.objects.count() == 0

    # 12. Database outage -> 503 (never falsely returns 200)
    with patch(
        "apps.notifications.views_webhooks.ingest_brevo_webhook_payload",
        side_effect=DatabaseError("simulated db outage"),
    ):
        res = client.post(
            "/api/v1/webhooks/brevo/",
            data=json.dumps(valid_payload),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
        )
        assert res.status_code == 503

    # 13. Valid authenticated request -> 200 accepted; duplicate -> 200 duplicate
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        res1 = client.post(
            "/api/v1/webhooks/brevo/",
            data=json.dumps(valid_payload),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
        )
        assert res1.status_code == 200
        assert res1.json() == {"status": "accepted"}

        res2 = client.post(
            "/api/v1/webhooks/brevo/",
            data=json.dumps(valid_payload),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-brevo-webhook-secret-6734",
        )
        assert res2.status_code == 200
        assert res2.json() == {"status": "duplicate"}

    assert BrevoWebhookEvent.objects.count() == 1
    stored = BrevoWebhookEvent.objects.get()
    assert stored.provider_message_id == "msg-auth-test-001@smtp-relay.mailin.fr"
    assert stored.recipient_email_hash == hash_email_address("candidate.one@example.com")
    assert stored.reason_code == "250 OK accepted"
    assert "candidate.one@example.com" not in stored.reason_code


@pytest.mark.django_db
def test_brevo_webhook_timestamps_replay_and_soft_bounce_future_guard(settings) -> None:
    """Verify timestamp parsing, replay/future rejection, and direct record_soft_bounce future guard."""
    import json

    from django.core.cache import cache
    from rest_framework.test import APIClient

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    settings.BREVO_WEBHOOK_SECRET = "test-ts-secret-6734"
    settings.BREVO_WEBHOOK_MAX_AGE_DAYS = 30

    client = APIClient()
    now = timezone.now()

    # Future timestamp > 5 minutes rejected at webhook endpoint
    future_payload = {
        "event": "soft_bounce",
        "email": "future-test@example.com",
        "message-id": "<msg-future-1>",
        "ts_event": int((now + timedelta(minutes=10)).timestamp()),
    }
    res = client.post(
        "/api/v1/webhooks/brevo/",
        data=json.dumps(future_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer test-ts-secret-6734",
    )
    assert res.status_code == 400

    # Minor clock skew (+2 minutes) accepted
    skew_payload = {
        "event": "delivered",
        "email": "skew-test@example.com",
        "message-id": "<msg-skew-1>",
        "ts_event": int((now + timedelta(minutes=2)).timestamp()),
    }
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        res = client.post(
            "/api/v1/webhooks/brevo/",
            data=json.dumps(skew_payload),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-ts-secret-6734",
        )
    assert res.status_code == 200
    assert res.json() == {"status": "accepted"}

    # Stale replay (> 30 days old) rejected
    stale_payload = {
        "event": "delivered",
        "email": "stale-test@example.com",
        "message-id": "<msg-stale-1>",
        "ts_event": int((now - timedelta(days=45)).timestamp()),
    }
    res = client.post(
        "/api/v1/webhooks/brevo/",
        data=json.dumps(stale_payload),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer test-ts-secret-6734",
    )
    assert res.status_code == 400

    # FINDING-67323-01: Direct record_soft_bounce() rejects occurred_at > now + 5 minutes
    with pytest.raises(ValidationError):
        record_soft_bounce(
            email="direct-future-sb@example.com",
            occurred_at=now + timedelta(minutes=6),
            provider_event_key="future-sb-key",
        )
    assert not EmailSuppression.objects.filter(email="direct-future-sb@example.com").exists()
    assert not SoftBounceEvent.objects.filter(provider_event_key="future-sb-key").exists()

    # Direct record_permanent_suppression() also rejects occurred_at > now + 5 minutes
    with pytest.raises(ValidationError):
        record_permanent_suppression(
            email="direct-future-hb@example.com",
            reason=SuppressionReason.HARD_BOUNCE,
            occurred_at=now + timedelta(minutes=6),
        )
    assert not EmailSuppression.objects.filter(email="direct-future-hb@example.com").exists()


@pytest.mark.django_db(transaction=True)
def test_brevo_webhook_concurrent_duplicate_ingestion_postgresql() -> None:
    """Real PostgreSQL barrier test: simultaneous duplicate webhooks produce 1 accepted + N-1 duplicate."""
    from apps.notifications.webhooks import ingest_brevo_webhook_payload

    now_ts = int(timezone.now().timestamp())
    payload = {
        "event": "delivered",
        "email": "concurrent-dup@example.com",
        "message-id": "<msg-conc-dup-1>",
        "ts_event": now_ts,
    }
    barrier = threading.Barrier(4)
    outcomes: list[str] = []
    errors: list[Exception] = []

    def worker() -> None:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
                outcome, _ = ingest_brevo_webhook_payload(payload)
            outcomes.append(outcome)
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors
    assert sorted(outcomes) == ["accepted", "duplicate", "duplicate", "duplicate"]
    assert BrevoWebhookEvent.objects.filter(provider_message_id="msg-conc-dup-1").count() == 1


@pytest.mark.django_db
def test_brevo_webhook_reconciliation_transitions_and_suppression_policies() -> None:
    """Verify event-specific transitions, out-of-order protection, hash check, and suppression rules."""
    from apps.notifications.webhooks import (
        drain_brevo_webhook_inbox,
        ingest_brevo_webhook_payload,
    )

    now = timezone.now()
    user_deliv = _create_user("reconcile-deliv@example.com", UserRole.JOB_SEEKER)
    user_hb = _create_user("reconcile-hb@example.com", UserRole.JOB_SEEKER)
    user_spam = _create_user("reconcile-spam@example.com", UserRole.JOB_SEEKER)
    user_sb = _create_user("reconcile-sb@example.com", UserRole.JOB_SEEKER)
    user_other = _create_user("reconcile-other@example.com", UserRole.JOB_SEEKER)

    # 1. DEFERRED -> DELIVERED -> late DEFERRED & late SOFT_BOUNCE do not downgrade or penalize
    deliv = _create_delivery_for_webhook(
        recipient=user_deliv,
        provider_message_id="<msg-lifecycle-1@smtp.brevo.com>",
    )
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        ingest_brevo_webhook_payload(
            {
                "event": "deferred",
                "email": user_deliv.email,
                "message-id": "<msg-lifecycle-1@smtp.brevo.com>",
                "ts_event": int((now - timedelta(minutes=10)).timestamp()),
            }
        )
    drain_brevo_webhook_inbox(batch_size=10)
    deliv.refresh_from_db()
    assert deliv.provider_status == ProviderDeliveryStatus.DEFERRED
    assert not EmailSuppression.objects.filter(email=user_deliv.email).exists()

    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        ingest_brevo_webhook_payload(
            {
                "event": "delivered",
                "email": user_deliv.email,
                "message-id": "msg-lifecycle-1@smtp.brevo.com",
                "ts_event": int((now - timedelta(minutes=5)).timestamp()),
            }
        )
    drain_brevo_webhook_inbox(batch_size=10)
    deliv.refresh_from_db()
    assert deliv.provider_status == ProviderDeliveryStatus.DELIVERED
    assert deliv.delivered_at is not None

    # Late DEFERRED and late SOFT_BOUNCE arriving after DELIVERED
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        ingest_brevo_webhook_payload(
            {
                "event": "deferred",
                "email": user_deliv.email,
                "message-id": "msg-lifecycle-1@smtp.brevo.com",
                "ts_event": int((now - timedelta(minutes=2)).timestamp()),
            }
        )
        ingest_brevo_webhook_payload(
            {
                "event": "soft_bounce",
                "email": user_deliv.email,
                "message-id": "msg-lifecycle-1@smtp.brevo.com",
                "ts_event": int((now - timedelta(minutes=1)).timestamp()),
            }
        )
    drain_brevo_webhook_inbox(batch_size=10)
    deliv.refresh_from_db()
    assert deliv.provider_status == ProviderDeliveryStatus.DELIVERED
    assert not EmailSuppression.objects.filter(email=user_deliv.email).exists()

    # 2. HARD_BOUNCE immediately suppresses + out-of-order SOFT_BOUNCE never overwrites
    deliv_hb = _create_delivery_for_webhook(
        recipient=user_hb,
        provider_message_id="<msg-hb-1>",
    )
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        ingest_brevo_webhook_payload(
            {
                "event": "hard_bounce",
                "email": user_hb.email,
                "message-id": "<msg-hb-1>",
                "ts_event": int((now - timedelta(minutes=3)).timestamp()),
            }
        )
    drain_brevo_webhook_inbox(batch_size=10)
    deliv_hb.refresh_from_db()
    assert deliv_hb.provider_status == ProviderDeliveryStatus.HARD_BOUNCE
    assert deliv_hb.bounced_at is not None
    hb_supp = EmailSuppression.objects.get(email=user_hb.email)
    assert hb_supp.is_active is True
    assert hb_supp.reason == SuppressionReason.HARD_BOUNCE

    # 3. SPAM after DELIVERED activates SPAM_COMPLAINT; UNSUBSCRIBED & BLOCKED stay distinct
    deliv_spam = _create_delivery_for_webhook(
        recipient=user_spam,
        provider_message_id="<msg-spam-1>",
    )
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        ingest_brevo_webhook_payload(
            {
                "event": "delivered",
                "email": user_spam.email,
                "message-id": "<msg-spam-1>",
                "ts_event": int((now - timedelta(minutes=8)).timestamp()),
            }
        )
        ingest_brevo_webhook_payload(
            {
                "event": "spam",
                "email": user_spam.email,
                "message-id": "<msg-spam-1>",
                "ts_event": int((now - timedelta(minutes=2)).timestamp()),
            }
        )
    drain_brevo_webhook_inbox(batch_size=10)
    deliv_spam.refresh_from_db()
    assert deliv_spam.provider_status == ProviderDeliveryStatus.SPAM
    spam_supp = EmailSuppression.objects.get(email=user_spam.email)
    assert spam_supp.is_active is True
    assert spam_supp.reason == SuppressionReason.SPAM_COMPLAINT

    # BLOCKED and UNSUBSCRIBED do not create HARD_BOUNCE/SPAM suppressions
    deliv_blocked = _create_delivery_for_webhook(
        recipient=user_other,
        provider_message_id="<msg-blocked-1>",
    )
    deliv_unsub = _create_delivery_for_webhook(
        recipient=user_other,
        provider_message_id="<msg-unsub-1>",
    )
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        ingest_brevo_webhook_payload(
            {
                "event": "blocked",
                "email": user_other.email,
                "message-id": "<msg-blocked-1>",
                "ts_event": int((now - timedelta(minutes=4)).timestamp()),
            }
        )
        ingest_brevo_webhook_payload(
            {
                "event": "unsubscribed",
                "email": user_other.email,
                "message-id": "<msg-unsub-1>",
                "ts_event": int((now - timedelta(minutes=3)).timestamp()),
            }
        )
    drain_brevo_webhook_inbox(batch_size=10)
    deliv_blocked.refresh_from_db()
    deliv_unsub.refresh_from_db()
    assert deliv_blocked.provider_status == ProviderDeliveryStatus.BLOCKED
    assert deliv_unsub.provider_status == ProviderDeliveryStatus.UNSUBSCRIBED
    assert not EmailSuppression.objects.filter(email=user_other.email, is_active=True).exists()

    # 4. 3 genuine soft bounces within 7 days trigger REPEATED_SOFT_BOUNCE suppression
    for i in range(3):
        mid = f"<msg-sb-seq-{i}>"
        _create_delivery_for_webhook(recipient=user_sb, provider_message_id=mid)
        with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
            ingest_brevo_webhook_payload(
                {
                    "event": "soft_bounce",
                    "email": user_sb.email,
                    "message-id": mid,
                    "ts_event": int((now - timedelta(days=2 - i, minutes=5)).timestamp()),
                }
            )
    drain_brevo_webhook_inbox(batch_size=10)
    sb_supp = EmailSuppression.objects.get(email=user_sb.email)
    assert sb_supp.is_active is True
    assert sb_supp.reason == SuppressionReason.REPEATED_SOFT_BOUNCE
    assert sb_supp.soft_bounce_count == 3

    # 5. Recipient email hash mismatch -> IGNORED, delivery untouched
    deliv_mismatch = _create_delivery_for_webhook(
        recipient=user_other,
        provider_message_id="<msg-mismatch-1>",
    )
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, mismatch_ev = ingest_brevo_webhook_payload(
            {
                "event": "hard_bounce",
                "email": "attacker-forged@example.com",
                "message-id": "<msg-mismatch-1>",
                "ts_event": int(now.timestamp()),
            }
        )
    drain_brevo_webhook_inbox(batch_size=10)
    mismatch_ev.refresh_from_db()
    deliv_mismatch.refresh_from_db()
    assert mismatch_ev.processing_status == WebhookProcessingStatus.IGNORED
    assert deliv_mismatch.provider_status == ProviderDeliveryStatus.ACCEPTED
    assert not EmailSuppression.objects.filter(email=user_other.email, is_active=True).exists()

    # 6. Unknown provider_message_id retries once then IGNORED
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, unknown_ev = ingest_brevo_webhook_payload(
            {
                "event": "delivered",
                "email": user_other.email,
                "message-id": "<msg-does-not-exist>",
                "ts_event": int(now.timestamp()),
            }
        )
    drain_brevo_webhook_inbox(batch_size=10)
    unknown_ev.refresh_from_db()
    assert unknown_ev.processing_status == WebhookProcessingStatus.PENDING
    assert unknown_ev.attempts == 1
    # Make next_attempt_at due and drain again -> IGNORED
    BrevoWebhookEvent.objects.filter(pk=unknown_ev.pk).update(next_attempt_at=now - timedelta(seconds=1))
    drain_brevo_webhook_inbox(batch_size=10)
    unknown_ev.refresh_from_db()
    assert unknown_ev.processing_status == WebhookProcessingStatus.IGNORED
    assert unknown_ev.attempts == 2


@pytest.mark.django_db(transaction=True)
def test_brevo_webhook_worker_concurrency_recovery_dead_letter_and_retention() -> None:
    """Verify SKIP LOCKED concurrency, abandoned recovery, dead-letter, 90d purge, and outbox_health."""
    import json
    from io import StringIO

    from django.core.management import call_command

    from apps.notifications.webhooks import (
        drain_brevo_webhook_inbox,
        ingest_brevo_webhook_payload,
        process_claimed_webhook_event,
        purge_old_brevo_webhook_events,
    )

    now = timezone.now()
    user = _create_user("worker-conc@example.com", UserRole.JOB_SEEKER)

    # 1. Real PostgreSQL multi-thread SKIP LOCKED worker concurrency (5 events, 3 workers)
    for i in range(5):
        mid = f"<msg-conc-work-{i}>"
        _create_delivery_for_webhook(recipient=user, provider_message_id=mid)
        with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
            ingest_brevo_webhook_payload(
                {
                    "event": "delivered",
                    "email": user.email,
                    "message-id": mid,
                    "ts_event": int((now - timedelta(seconds=10 + i)).timestamp()),
                }
            )

    barrier = threading.Barrier(3)
    totals: list[dict[str, int]] = []
    errors: list[Exception] = []

    def drain_worker() -> None:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            totals.append(drain_brevo_webhook_inbox(batch_size=10))
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=drain_worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors
    assert sum(t["processed"] for t in totals) == 5
    assert BrevoWebhookEvent.objects.filter(processing_status=WebhookProcessingStatus.PROCESSED).count() == 5

    # 2. Abandoned PROCESSING recovery + stale worker LEASE_LOST protection
    _create_delivery_for_webhook(recipient=user, provider_message_id="<msg-abandoned-1>")
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, abandoned_ev = ingest_brevo_webhook_payload(
            {
                "event": "delivered",
                "email": user.email,
                "message-id": "<msg-abandoned-1>",
                "ts_event": int(now.timestamp()),
            }
        )
    from apps.notifications.webhooks import generate_webhook_claim_token

    stale_token = generate_webhook_claim_token()
    stale_lease = now - timedelta(seconds=300)
    BrevoWebhookEvent.objects.filter(pk=abandoned_ev.pk).update(
        processing_status=WebhookProcessingStatus.PROCESSING,
        attempts=1,
        locked_by=stale_token,
        lease_expires_at=stale_lease,
    )
    # Reclaim and process via normal drain
    result = drain_brevo_webhook_inbox(batch_size=5, lease_seconds=180)
    assert result["processed"] == 1
    abandoned_ev.refresh_from_db()
    assert abandoned_ev.processing_status == WebhookProcessingStatus.PROCESSED
    assert abandoned_ev.attempts == 2
    assert abandoned_ev.locked_by == ""
    assert abandoned_ev.lease_expires_at is None
    # Stale worker holding old claim token cannot overwrite
    assert (
        process_claimed_webhook_event(abandoned_ev.pk, expected_claim_token=stale_token)
        == "LEASE_LOST"
    )

    # 3. Repeated failure -> bounded retry -> DEAD_LETTER
    _create_delivery_for_webhook(recipient=user, provider_message_id="<msg-dlq-1>")
    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, dlq_ev = ingest_brevo_webhook_payload(
            {
                "event": "delivered",
                "email": user.email,
                "message-id": "<msg-dlq-1>",
                "ts_event": int(now.timestamp()),
            }
        )
    with patch(
        "apps.notifications.webhooks._reconcile_matched_delivery",
        side_effect=RuntimeError("simulated reconciliation failure"),
    ):
        for attempt in range(2):
            BrevoWebhookEvent.objects.filter(pk=dlq_ev.pk).update(
                next_attempt_at=now - timedelta(seconds=1)
            )
            drain_brevo_webhook_inbox(batch_size=5, max_attempts=2)
    dlq_ev.refresh_from_db()
    assert dlq_ev.processing_status == WebhookProcessingStatus.DEAD_LETTER
    assert dlq_ev.attempts == 2
    assert "RuntimeError" in dlq_ev.last_error

    # 4. Bounded 90-day retention purge deletes ONLY old PROCESSED/IGNORED, never active/pending/DLQ/suppression
    old_ts = now - timedelta(days=95)
    # Age 3 of the 5 processed rows beyond 90 days
    old_pks = list(
        BrevoWebhookEvent.objects.filter(processing_status=WebhookProcessingStatus.PROCESSED)
        .values_list("pk", flat=True)[:3]
    )
    BrevoWebhookEvent.objects.filter(pk__in=old_pks).update(processed_at=old_ts)
    # Also create an active suppression to verify purge never touches suppressions
    supp = record_permanent_suppression(email="keep-suppressed@example.com", reason=SuppressionReason.HARD_BOUNCE)

    deleted_batch_1 = purge_old_brevo_webhook_events(retention_days=90, batch_size=2)
    assert deleted_batch_1 == 2
    deleted_batch_2 = purge_old_brevo_webhook_events(retention_days=90, batch_size=2)
    assert deleted_batch_2 == 1
    assert BrevoWebhookEvent.objects.filter(pk=dlq_ev.pk).exists()
    assert EmailSuppression.objects.filter(pk=supp.pk).exists()

    # 5. outbox_health --json reports webhook + suppression metrics with zero PII
    buf = StringIO()
    call_command("outbox_health", "--json", stdout=buf)
    raw_output = buf.getvalue()
    assert "keep-suppressed@example.com" not in raw_output
    assert user.email not in raw_output
    health = json.loads(raw_output)
    assert health["webhooks"]["dead_letter_count"] >= 1
    assert "oldest_pending_age_seconds" in health["webhooks"]
    assert health["suppressions"]["by_reason"]["hard_bounce"] >= 1


@pytest.mark.django_db
def test_brevo_webhook_rate_limiting(settings) -> None:
    """Verify IP-scoped throttling on POST /api/v1/webhooks/brevo/."""
    import json

    from django.core.cache import cache
    from rest_framework.test import APIClient

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    settings.BREVO_WEBHOOK_SECRET = "test-throttle-secret-6734"

    client = APIClient()
    now_ts = int(timezone.now().timestamp())
    payload = json.dumps({"event": "opened", "email": "user@example.com", "ts_event": now_ts})

    with patch(
        "apps.notifications.throttling.BrevoWebhookThrottle.get_rate",
        return_value="2/min",
    ):
        r1 = client.post(
            "/api/v1/webhooks/brevo/",
            data=payload,
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-throttle-secret-6734",
        )
        r2 = client.post(
            "/api/v1/webhooks/brevo/",
            data=payload,
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-throttle-secret-6734",
        )
        r3 = client.post(
            "/api/v1/webhooks/brevo/",
            data=payload,
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-throttle-secret-6734",
        )
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429


# =============================================================================
# Phase 6.7.3.4.2: Webhook Worker Fencing, Crash Recovery & Privacy Remediation
# =============================================================================


@pytest.mark.django_db
def test_webhook_expired_lease_without_reclaim_and_invalid_tokens_fail_closed() -> None:
    """FINDING-67341-01: Expired lease without reclaim and invalid/missing tokens fail closed with zero mutations."""
    import uuid

    from apps.notifications.webhooks import (
        claim_next_webhook_event,
        generate_webhook_claim_token,
        ingest_brevo_webhook_payload,
        process_claimed_webhook_event,
    )

    now = timezone.now()
    user = _create_user("expired-no-reclaim@example.com", UserRole.JOB_SEEKER)
    deliv = _create_delivery_for_webhook(recipient=user, provider_message_id="<msg-exp-noreclaim>")

    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, ev = ingest_brevo_webhook_payload(
            {
                "event": "hard_bounce",
                "email": user.email,
                "message-id": "<msg-exp-noreclaim>",
                "ts_event": int(now.timestamp()),
            }
        )

    claimed = claim_next_webhook_event(lease_seconds=180, max_attempts=5)
    assert claimed is not None
    ev_id, token_a = claimed
    assert ev_id == ev.pk
    assert len(token_a) == 36

    # Missing keyword argument rejected by Python TypeError
    with pytest.raises(TypeError):
        process_claimed_webhook_event(ev_id)  # type: ignore[call-arg]

    # Null, blank, whitespace, malformed, truncated, UUID1, uppercase UUID4, and wrong UUID4 fail closed
    for bad_token in [
        None,
        "",
        "   ",
        "not-a-uuid",
        token_a[:8],
        str(uuid.uuid1()),
        token_a.upper(),
        generate_webhook_claim_token(),
    ]:
        assert (
            process_claimed_webhook_event(ev_id, expected_claim_token=bad_token)  # type: ignore[arg-type]
            == "LEASE_LOST"
        )

    # Expire lease WITHOUT any other worker reclaiming the row
    BrevoWebhookEvent.objects.filter(pk=ev_id).update(
        lease_expires_at=now - timedelta(seconds=120)
    )
    assert (
        process_claimed_webhook_event(ev_id, expected_claim_token=token_a) == "LEASE_LOST"
    )

    # Zero mutations to delivery, suppression, soft-bounce, and inbox remains recoverable
    deliv.refresh_from_db()
    assert deliv.provider_status == ProviderDeliveryStatus.ACCEPTED
    assert deliv.bounced_at is None
    assert not EmailSuppression.objects.filter(email=user.email).exists()
    assert not SoftBounceEvent.objects.exists()

    ev.refresh_from_db()
    assert ev.processing_status == WebhookProcessingStatus.PROCESSING
    assert ev.locked_by == token_a
    assert ev.attempts == 1


@pytest.mark.django_db
def test_webhook_stale_worker_after_reclaim_and_atomic_rollback() -> None:
    """FINDING-67341-01: Reclaim replaces token, blocks stale worker, and rolls back partial DB writes on error."""
    from apps.notifications.webhooks import (
        claim_next_webhook_event,
        ingest_brevo_webhook_payload,
        process_claimed_webhook_event,
    )

    now = timezone.now()
    user = _create_user("reclaim-atomic@example.com", UserRole.JOB_SEEKER)
    deliv = _create_delivery_for_webhook(recipient=user, provider_message_id="<msg-reclaim-atomic>")

    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, ev = ingest_brevo_webhook_payload(
            {
                "event": "hard_bounce",
                "email": user.email,
                "message-id": "<msg-reclaim-atomic>",
                "ts_event": int(now.timestamp()),
            }
        )

    # Worker A claims -> lease expires -> Worker B reclaims with a fresh UUID4 token
    ev_id_a, token_a = claim_next_webhook_event(lease_seconds=180, max_attempts=5)
    assert ev_id_a == ev.pk
    BrevoWebhookEvent.objects.filter(pk=ev.pk).update(
        lease_expires_at=now - timedelta(seconds=60)
    )
    ev_id_b, token_b = claim_next_webhook_event(lease_seconds=180, max_attempts=5)
    assert ev_id_b == ev.pk
    assert token_b != token_a

    # Worker A attempts processing -> LEASE_LOST, Worker B's claim intact
    assert process_claimed_webhook_event(ev.pk, expected_claim_token=token_a) == "LEASE_LOST"
    ev.refresh_from_db()
    assert ev.processing_status == WebhookProcessingStatus.PROCESSING
    assert ev.locked_by == token_b
    assert ev.attempts == 2

    # Atomic rollback test: mutate delivery + suppression inside reconciliation, then raise error
    def partial_then_fail(*, delivery, event):
        delivery.provider_status = ProviderDeliveryStatus.HARD_BOUNCE
        delivery.save(update_fields=["provider_status"])
        record_permanent_suppression(
            email=delivery.recipient_user.email,
            reason=SuppressionReason.HARD_BOUNCE,
            user=delivery.recipient_user,
        )
        raise RuntimeError("boom after partial side effects")

    with patch(
        "apps.notifications.webhooks._reconcile_matched_delivery",
        side_effect=partial_then_fail,
    ):
        outcome = process_claimed_webhook_event(
            ev.pk,
            expected_claim_token=token_b,
            max_attempts=5,
        )
    assert outcome == WebhookProcessingStatus.PENDING

    # Partial delivery & suppression mutations were rolled back atomically, and claim cleared
    deliv.refresh_from_db()
    assert deliv.provider_status == ProviderDeliveryStatus.ACCEPTED
    assert not EmailSuppression.objects.filter(email=user.email).exists()
    ev.refresh_from_db()
    assert ev.processing_status == WebhookProcessingStatus.PENDING
    assert ev.locked_by == ""
    assert ev.lease_expires_at is None


@pytest.mark.django_db(transaction=True)
def test_webhook_concurrent_processing_and_reclaim_postgresql() -> None:
    """Real PostgreSQL barrier test: concurrent stale Worker A vs reclaiming Worker B causes zero conflicts."""
    from apps.notifications.webhooks import (
        claim_next_webhook_event,
        ingest_brevo_webhook_payload,
        process_claimed_webhook_event,
    )

    now = timezone.now()
    user = _create_user("conc-fencing@example.com", UserRole.JOB_SEEKER)
    deliv = _create_delivery_for_webhook(recipient=user, provider_message_id="<msg-conc-fence>")

    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, ev = ingest_brevo_webhook_payload(
            {
                "event": "hard_bounce",
                "email": user.email,
                "message-id": "<msg-conc-fence>",
                "ts_event": int(now.timestamp()),
            }
        )

    ev_id, token_a = claim_next_webhook_event(lease_seconds=180, max_attempts=5)
    assert ev_id == ev.pk
    # Expire Worker A's lease before the race
    BrevoWebhookEvent.objects.filter(pk=ev.pk).update(
        lease_expires_at=now - timedelta(seconds=60)
    )

    barrier = threading.Barrier(2)
    results: dict[str, str] = {}
    errors: list[Exception] = []

    def stale_worker_a() -> None:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            results["worker_a"] = process_claimed_webhook_event(
                ev.pk,
                expected_claim_token=token_a,
            )
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    def reclaiming_worker_b() -> None:
        import time

        connections.close_all()
        try:
            barrier.wait(timeout=5)
            claimed_b = None
            for _ in range(10):
                claimed_b = claim_next_webhook_event(lease_seconds=180, max_attempts=5)
                if claimed_b is not None:
                    break
                time.sleep(0.02)
            assert claimed_b is not None
            _, token_b = claimed_b
            results["worker_b"] = process_claimed_webhook_event(
                ev.pk,
                expected_claim_token=token_b,
            )
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    t_a = threading.Thread(target=stale_worker_a)
    t_b = threading.Thread(target=reclaiming_worker_b)
    t_a.start()
    t_b.start()
    t_a.join(timeout=10)
    t_b.join(timeout=10)

    assert not errors
    assert results["worker_a"] == "LEASE_LOST"
    assert results["worker_b"] == WebhookProcessingStatus.PROCESSED
    deliv.refresh_from_db()
    assert deliv.provider_status == ProviderDeliveryStatus.HARD_BOUNCE
    assert EmailSuppression.objects.filter(email=user.email, is_active=True).count() == 1
    ev.refresh_from_db()
    assert ev.processing_status == WebhookProcessingStatus.PROCESSED
    assert ev.locked_by == ""
    assert ev.lease_expires_at is None


@pytest.mark.django_db
def test_webhook_repeated_worker_crashes_dead_letter_at_max_attempts() -> None:
    """FINDING-67341-02: Crash-looping PROCESSING events dead-letter at max_attempts without blocking others."""
    from apps.notifications.webhooks import (
        claim_next_webhook_event,
        ingest_brevo_webhook_payload,
        process_claimed_webhook_event,
    )

    now = timezone.now()
    user = _create_user("crash-loop@example.com", UserRole.JOB_SEEKER)
    _create_delivery_for_webhook(recipient=user, provider_message_id="<msg-poison-crash>")
    healthy_deliv = _create_delivery_for_webhook(
        recipient=user, provider_message_id="<msg-healthy-sibling>"
    )

    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, poison_ev = ingest_brevo_webhook_payload(
            {
                "event": "delivered",
                "email": user.email,
                "message-id": "<msg-poison-crash>",
                "ts_event": int((now - timedelta(seconds=30)).timestamp()),
            }
        )
        _, healthy_ev = ingest_brevo_webhook_payload(
            {
                "event": "delivered",
                "email": user.email,
                "message-id": "<msg-healthy-sibling>",
                "ts_event": int((now - timedelta(seconds=10)).timestamp()),
            }
        )

    # Simulate 3 worker crashes on poison_ev (attempts 1 -> 2 -> 3) without running exception handler
    seen_tokens: set[str] = set()
    for expected_attempt in range(1, 4):
        claimed = claim_next_webhook_event(lease_seconds=180, max_attempts=3)
        assert claimed is not None
        claimed_id, token = claimed
        assert claimed_id == poison_ev.pk
        assert token not in seen_tokens
        seen_tokens.add(token)
        poison_ev.refresh_from_db()
        assert poison_ev.attempts == expected_attempt
        # Simulate crash + lease expiry
        BrevoWebhookEvent.objects.filter(pk=poison_ev.pk).update(
            lease_expires_at=now - timedelta(seconds=60)
        )

    # 4th claim call: poison_ev is at max_attempts (3) -> dead-lettered WITHOUT incrementing attempts,
    # and claim immediately moves on to healthy_ev!
    next_claim = claim_next_webhook_event(lease_seconds=180, max_attempts=3)
    assert next_claim is not None
    next_id, next_token = next_claim
    assert next_id == healthy_ev.pk

    poison_ev.refresh_from_db()
    assert poison_ev.processing_status == WebhookProcessingStatus.DEAD_LETTER
    assert poison_ev.attempts == 3  # NOT incremented during dead-letter transition
    assert poison_ev.locked_by == ""
    assert poison_ev.lease_expires_at is None
    assert poison_ev.processed_at is not None

    # Healthy sibling processes cleanly
    assert (
        process_claimed_webhook_event(healthy_ev.pk, expected_claim_token=next_token)
        == WebhookProcessingStatus.PROCESSED
    )
    healthy_deliv.refresh_from_db()
    assert healthy_deliv.provider_status == ProviderDeliveryStatus.DELIVERED

    # DEAD_LETTER event is never reclaimed again
    assert claim_next_webhook_event(lease_seconds=180, max_attempts=3) is None


@pytest.mark.django_db
def test_webhook_exception_privacy_sanitizes_last_error_and_admin_hides_locked_by() -> None:
    """FINDING-67341-03: Persisted last_error never stores str(exc), PII, or tokens; Admin hides locked_by."""
    from apps.notifications.admin import BrevoWebhookEventAdmin
    from apps.notifications.webhooks import (
        claim_next_webhook_event,
        ingest_brevo_webhook_payload,
        process_claimed_webhook_event,
    )

    now = timezone.now()
    user = _create_user("pii-exc-test@example.com", UserRole.JOB_SEEKER)
    _create_delivery_for_webhook(recipient=user, provider_message_id="<msg-pii-exc>")

    with patch("apps.notifications.webhooks._schedule_webhook_inbox_processing"):
        _, ev = ingest_brevo_webhook_payload(
            {
                "event": "delivered",
                "email": user.email,
                "message-id": "<msg-pii-exc>",
                "ts_event": int(now.timestamp()),
            }
        )

    ev_id, token = claim_next_webhook_event(lease_seconds=180, max_attempts=5)
    sensitive_msg = (
        f"Failed for {user.email} Authorization: Bearer super-secret-token-999 "
        'raw_payload={"secret":"leak"}'
    )
    with patch(
        "apps.notifications.webhooks._reconcile_matched_delivery",
        side_effect=RuntimeError(sensitive_msg),
    ):
        outcome = process_claimed_webhook_event(ev_id, expected_claim_token=token, max_attempts=5)

    assert outcome == WebhookProcessingStatus.PENDING
    ev.refresh_from_db()
    assert ev.last_error == "Reconciliation error (RuntimeError)"
    assert user.email not in ev.last_error
    assert "super-secret-token-999" not in ev.last_error
    assert "Authorization" not in ev.last_error
    assert "raw_payload" not in ev.last_error
    assert ev.locked_by == ""
    assert ev.lease_expires_at is None

    # Django Admin never exposes locked_by claim tokens
    assert "locked_by" in (BrevoWebhookEventAdmin.exclude or ())
    assert "locked_by" not in BrevoWebhookEventAdmin.list_display
    assert "locked_by" not in BrevoWebhookEventAdmin.search_fields
    assert "locked_by" not in BrevoWebhookEventAdmin.readonly_fields


# =============================================================================
# Phase 6.7.3.6.1: Focused Outbox Crash-Recovery Remediation Tests
# =============================================================================


@pytest.mark.django_db
def test_outbox_crash_recovery_enforces_max_attempts_and_does_not_starve_siblings(settings) -> None:
    """GANTAV-NOTIF-E2E-001: Exhausted abandoned PROCESSING outbox events dead-letter without blocking siblings."""
    settings.OUTBOX_MAX_ATTEMPTS = 3

    fx_poison = _build_marketplace_fixture("outbox-crash-p")
    fx_healthy = _build_marketplace_fixture("outbox-crash-h")

    app_poison = submit_application(
        candidate_user=fx_poison["candidate"],
        job=fx_poison["job"],
        document=None,
        cv_consent_accepted=False,
    )
    poison_ev = ApplicationOutboxEvent.objects.get(
        application=app_poison,
        event_type=OutboxEventType.APPLICATION_SUBMITTED,
    )

    app_healthy = submit_application(
        candidate_user=fx_healthy["candidate"],
        job=fx_healthy["job"],
        document=None,
        cv_consent_accepted=False,
    )
    healthy_ev = ApplicationOutboxEvent.objects.get(
        application=app_healthy,
        event_type=OutboxEventType.APPLICATION_SUBMITTED,
    )
    # Ensure poison_ev orders strictly before healthy_ev
    now = timezone.now()
    ApplicationOutboxEvent.objects.filter(pk=poison_ev.pk).update(
        created_at=now - timedelta(minutes=10)
    )
    ApplicationOutboxEvent.objects.filter(pk=healthy_ev.pk).update(
        created_at=now - timedelta(minutes=5)
    )

    # Simulate 3 worker crashes on poison_ev (attempts 1 -> 2 -> 3) without finalizing
    last_token = ""
    for expected_attempt in range(1, 4):
        token = generate_claim_token(f"crash-worker-{expected_attempt}")
        claimed = claim_due_outbox_events(batch_size=1, worker_id=token)
        assert claimed == [poison_ev.pk]
        poison_ev.refresh_from_db()
        assert poison_ev.status == OutboxEventStatus.PROCESSING
        assert poison_ev.attempts == expected_attempt
        assert poison_ev.locked_by == token
        last_token = token
        # Simulate worker crash + lease expiry
        ApplicationOutboxEvent.objects.filter(pk=poison_ev.pk).update(
            lease_expires_at=now - timedelta(seconds=60)
        )

    # 4th claim: poison_ev is at max_attempts (3) -> terminalized to DEAD_LETTER without incrementing attempts,
    # and claim immediately continues to claim healthy_ev!
    healthy_token = generate_claim_token("healthy-worker")
    claimed_next = claim_due_outbox_events(batch_size=1, worker_id=healthy_token)
    assert claimed_next == [healthy_ev.pk]

    poison_ev.refresh_from_db()
    assert poison_ev.status == OutboxEventStatus.DEAD_LETTER
    assert poison_ev.attempts == 3  # NOT incremented on terminalization
    assert poison_ev.locked_by == ""
    assert poison_ev.locked_at is None
    assert poison_ev.lease_expires_at is None
    assert poison_ev.next_attempt_at is None
    assert poison_ev.processed_at is not None
    assert "OUTBOX_CRASH_RECOVERY_MAX_ATTEMPTS" in poison_ev.last_error
    assert fx_poison["candidate"].email not in poison_ev.last_error

    # Stale worker holding old token cannot process or mutate the terminalized event
    with patch("apps.notifications.outbox.send_transactional_email") as mock_send:
        stale_outcome = process_claimed_outbox_event(poison_ev.pk, expected_worker_id=last_token)
    assert stale_outcome == "SKIPPED"
    mock_send.assert_not_called()
    poison_ev.refresh_from_db()
    assert poison_ev.status == OutboxEventStatus.DEAD_LETTER

    # Healthy sibling processes cleanly
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        return_value=EmailSendResult("ok-healthy", "brevo"),
    ):
        healthy_outcome = process_claimed_outbox_event(
            healthy_ev.pk,
            expected_worker_id=healthy_token,
        )
    assert healthy_outcome == OutboxEventStatus.SENT

    # DEAD_LETTER poison event is never reclaimed again
    assert claim_due_outbox_events(batch_size=5, worker_id=generate_claim_token("later")) == []


@pytest.mark.django_db(transaction=True)
def test_outbox_concurrent_crash_recovery_postgresql(settings) -> None:
    """Real PostgreSQL barrier test: concurrent workers dead-letter exhausted row and claim siblings cleanly."""
    settings.OUTBOX_MAX_ATTEMPTS = 3
    now = timezone.now()

    fx_p = _build_marketplace_fixture("conc-cr-p")
    fx_s1 = _build_marketplace_fixture("conc-cr-1")
    fx_s2 = _build_marketplace_fixture("conc-cr-2")

    app_p = submit_application(candidate_user=fx_p["candidate"], job=fx_p["job"], document=None, cv_consent_accepted=False)
    app_1 = submit_application(candidate_user=fx_s1["candidate"], job=fx_s1["job"], document=None, cv_consent_accepted=False)
    app_2 = submit_application(candidate_user=fx_s2["candidate"], job=fx_s2["job"], document=None, cv_consent_accepted=False)

    ev_p = ApplicationOutboxEvent.objects.get(application=app_p, event_type=OutboxEventType.APPLICATION_SUBMITTED)
    ev_1 = ApplicationOutboxEvent.objects.get(application=app_1, event_type=OutboxEventType.APPLICATION_SUBMITTED)
    ev_2 = ApplicationOutboxEvent.objects.get(application=app_2, event_type=OutboxEventType.APPLICATION_SUBMITTED)

    # Set ev_p as an expired abandoned PROCESSING row already at max_attempts=3
    ApplicationOutboxEvent.objects.filter(pk=ev_p.pk).update(
        status=OutboxEventStatus.PROCESSING,
        attempts=3,
        locked_by=generate_claim_token("crashed"),
        locked_at=now - timedelta(minutes=10),
        lease_expires_at=now - timedelta(minutes=5),
        created_at=now - timedelta(minutes=20),
    )

    barrier = threading.Barrier(3)
    claimed_all: list[list] = []
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            ids = claim_due_outbox_events(
                batch_size=1,
                worker_id=generate_claim_token(f"conc-w-{idx}"),
                max_attempts=3,
            )
            claimed_all.append(ids)
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not errors
    flat_claimed = [eid for batch in claimed_all for eid in batch]
    assert ev_p.pk not in flat_claimed
    assert sorted(flat_claimed) == sorted([ev_1.pk, ev_2.pk])

    ev_p.refresh_from_db()
    assert ev_p.status == OutboxEventStatus.DEAD_LETTER
    assert ev_p.attempts == 3
    assert ev_p.locked_by == ""
    assert ev_p.lease_expires_at is None
