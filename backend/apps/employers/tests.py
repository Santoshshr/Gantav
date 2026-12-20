"""PostgreSQL tests for Phase 7.2.2 employer verification, visibility, admin, outbox, and concurrency."""
from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User, UserRole
from apps.applications.constants import (
    ApplicationStatus,
    OutboxEventStatus,
    OutboxEventType,
)
from apps.applications.models import (
    ApplicationDocument,
    ApplicationOutboxEvent,
    JobApplication,
)
from apps.applications.permissions import verify_employer_cv_access_authorization
from apps.applications.services import submit_application
from apps.applications.state_machine import (
    ApplicationEligibilityError,
    ApplicationPermissionError,
)
from apps.candidates.models import JobSeekerProfile
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    EmployerOrganizationAuditLog,
    MembershipRole,
    OrganizationAuditAction,
    OrganizationVerificationStatus,
)
from apps.employers.services import (
    EmployerDomainError,
    EmployerTransitionError,
    approve_organization,
    reinstate_organization,
    reject_organization,
    resubmit_organization_verification,
    suspend_organization,
)
from apps.jobs.models import JobCategory, JobPosting, JobStatus, WorkplaceType
from apps.jobs.services import (
    JobTransitionError,
    approve_job_posting,
    close_job_posting,
    create_job_draft,
    duplicate_job_posting,
    expire_overdue_jobs,
    pause_job_posting,
    reject_job_posting,
    submit_job_for_publication,
)
from apps.notifications.models import (
    EmailSuppression,
    NotificationDelivery,
    NotificationDeliveryStatus,
    NotificationPreference,
    SuppressionReason,
)
from apps.notifications.outbox import claim_due_outbox_events, process_claimed_outbox_event
from apps.storage.models import CandidateDocument, DocumentStatus, ScanStatus


def _create_user(
    *,
    email: str,
    role: str = UserRole.EMPLOYER,
    is_staff: bool = False,
    is_superuser: bool = False,
    verified: bool = True,
    full_name: str = "Test User",
) -> User:
    user = User.objects.create_user(
        email=email,
        password="StrongPassword!123",
        full_name=full_name,
        role=role,
        is_staff=is_staff,
        is_superuser=is_superuser,
        is_email_verified=verified,
        email_verified_at=timezone.now() if verified else None,
        account_status=AccountStatus.ACTIVE if verified else AccountStatus.UNVERIFIED,
    )
    return user


def _create_org_with_member(
    *,
    name: str,
    slug: str,
    user: User,
    role: str = MembershipRole.OWNER,
    status: str = OrganizationVerificationStatus.PENDING,
) -> tuple[EmployerOrganization, EmployerMembership]:
    org = EmployerOrganization.objects.create(
        name=name,
        slug=slug,
        verification_status=status,
        verified_at=timezone.now() if status == OrganizationVerificationStatus.VERIFIED else None,
    )
    membership = EmployerMembership.objects.create(
        user=user,
        organization=org,
        role=role,
        is_active=True,
    )
    return org, membership


def _create_category(slug: str = "engineering") -> JobCategory:
    cat, _ = JobCategory.objects.get_or_create(
        slug=slug,
        defaults={"name": slug.title(), "is_active": True},
    )
    return cat


def _create_remote_job(
    *,
    org: EmployerOrganization,
    actor: User,
    category: JobCategory,
    title: str = "Senior Backend Engineer",
) -> JobPosting:
    return create_job_draft(
        organization=org,
        actor=actor,
        data={
            "title": title,
            "description": "Build and scale GANTAV backend services using Django and PostgreSQL in Nepal.",
            "category": category,
            "workplace_type": WorkplaceType.REMOTE,
            "application_deadline": timezone.now() + timedelta(days=20),
        },
    )


@pytest.mark.django_db
def test_organization_lifecycle_and_exact_reinstatement():
    superadmin = _create_user(
        email="superadmin-life@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-life@gantav.np")
    org, _ = _create_org_with_member(
        name="Himalaya Tech",
        slug="himalaya-tech",
        user=owner,
        status=OrganizationVerificationStatus.PENDING,
    )

    # 1. PENDING -> SUSPENDED -> PENDING
    suspend_organization(
        organization_id=org.id,
        actor=superadmin,
        reason="Suspicious registration details under investigation.",
    )
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.SUSPENDED
    assert org.suspended_from_status == OrganizationVerificationStatus.PENDING
    assert org.suspended_at is not None
    assert org.suspension_reason == "Suspicious registration details under investigation."

    # Repeated suspend rejected without creating extra audit logs
    audit_count_before = EmployerOrganizationAuditLog.objects.filter(organization=org).count()
    with pytest.raises(EmployerTransitionError):
        suspend_organization(organization_id=org.id, actor=superadmin, reason="Duplicate suspend")
    assert EmployerOrganizationAuditLog.objects.filter(organization=org).count() == audit_count_before

    # Cannot approve directly while SUSPENDED
    with pytest.raises(EmployerTransitionError):
        approve_organization(organization_id=org.id, actor=superadmin)

    reinstate_organization(organization_id=org.id, actor=superadmin, reason="Investigation cleared.")
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.PENDING
    assert org.suspended_from_status == ""
    assert org.suspended_at is None
    assert org.suspension_reason == ""

    # Cannot reinstate an active org
    with pytest.raises(EmployerTransitionError):
        reinstate_organization(organization_id=org.id, actor=superadmin)

    # 2. PENDING -> VERIFIED -> SUSPENDED -> VERIFIED
    approve_organization(organization_id=org.id, actor=superadmin, reason="Verified manually.")
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.VERIFIED
    assert org.verified_at is not None
    assert org.verified_by_id == superadmin.id

    suspend_organization(organization_id=org.id, actor=superadmin, reason="Temporary compliance hold.")
    org.refresh_from_db()
    assert org.suspended_from_status == OrganizationVerificationStatus.VERIFIED

    reinstate_organization(organization_id=org.id, actor=superadmin)
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.VERIFIED

    # 3. VERIFIED -> REJECTED -> SUSPENDED -> REJECTED (MUST NOT falsely restore VERIFIED despite historical verified_at)
    reject_organization(organization_id=org.id, actor=superadmin, reason="Failed periodic re-verification.")
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.REJECTED
    assert org.verified_at is not None  # Historical timestamp still present

    suspend_organization(organization_id=org.id, actor=superadmin, reason="Repeated policy violation.")
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.SUSPENDED
    assert org.suspended_from_status == OrganizationVerificationStatus.REJECTED

    reinstate_organization(organization_id=org.id, actor=superadmin)
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.REJECTED

    # 4. REJECTED -> PENDING (employer resubmits) -> VERIFIED (explicit superadmin approval)
    resubmit_organization_verification(organization_id=org.id, actor=owner, note="Updated legal details.")
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.PENDING
    assert org.rejection_reason == ""

    # Prior rejection remains preserved in immutable audit history
    assert EmployerOrganizationAuditLog.objects.filter(
        organization=org,
        action=OrganizationAuditAction.REJECT,
        reason="Failed periodic re-verification.",
    ).exists()

    approve_organization(organization_id=org.id, actor=superadmin)
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.VERIFIED


@pytest.mark.django_db
def test_audit_log_immutability_and_protect_constraints():
    superadmin = _create_user(
        email="superadmin-audit@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-audit@gantav.np")
    org, _ = _create_org_with_member(name="Audit Corp", slug="audit-corp", user=owner)
    approve_organization(organization_id=org.id, actor=superadmin)

    audit = EmployerOrganizationAuditLog.objects.get(organization=org)

    with pytest.raises(PermissionError):
        audit.reason = "Tampered"
        audit.save()

    with pytest.raises(PermissionError):
        audit.delete()

    with pytest.raises(PermissionError):
        EmployerOrganizationAuditLog.objects.filter(pk=audit.pk).update(reason="Tampered")

    with pytest.raises(PermissionError):
        EmployerOrganizationAuditLog.objects.filter(pk=audit.pk).delete()

    # Django 5.2 bulk_update() delegates to QuerySet.update() -> already blocked
    audit.refresh_from_db()
    original_reason = audit.reason
    audit.reason = "Bulk tampered"
    with pytest.raises(PermissionError):
        with transaction.atomic():
            EmployerOrganizationAuditLog.objects.bulk_update([audit], ["reason"])
    audit.refresh_from_db()
    assert audit.reason == original_reason

    # PROTECT prevents deleting organization with audit history
    with pytest.raises(ProtectedError):
        org.delete()


@pytest.mark.django_db
def test_db_check_constraints_for_suspension_metadata():
    org = EmployerOrganization.objects.create(
        name="Constraint Co",
        slug="constraint-co",
        verification_status=OrganizationVerificationStatus.PENDING,
    )
    # Cannot set SUSPENDED without metadata
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            EmployerOrganization.objects.filter(pk=org.pk).update(
                verification_status=OrganizationVerificationStatus.SUSPENDED,
            )

    # Cannot leave suspension metadata on non-SUSPENDED org
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            EmployerOrganization.objects.filter(pk=org.pk).update(
                suspended_from_status=OrganizationVerificationStatus.PENDING,
            )


@pytest.mark.django_db
def test_employer_api_validation_isolation_privacy_and_resubmission():
    superadmin = _create_user(
        email="superadmin-api@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-api@gantav.np")
    viewer = _create_user(email="viewer-api@gantav.np")
    outsider = _create_user(email="outsider-api@gantav.np")

    org, _ = _create_org_with_member(name="Everest Labs", slug="everest-labs", user=owner)
    EmployerMembership.objects.create(
        user=viewer,
        organization=org,
        role=MembershipRole.VIEWER,
        is_active=True,
    )
    _create_org_with_member(name="Other Co", slug="other-co", user=outsider)

    owner_client = APIClient()
    owner_client.force_authenticate(user=owner)
    viewer_client = APIClient()
    viewer_client.force_authenticate(user=viewer)
    outsider_client = APIClient()
    outsider_client.force_authenticate(user=outsider)

    detail_url = reverse("employer-org-detail", args=[org.id])
    resubmit_url = reverse("employer-org-resubmit-verification", args=[org.id])

    # Cross-org IDOR blocked
    assert outsider_client.get(detail_url).status_code == 403
    assert outsider_client.post(resubmit_url, {}, format="json").status_code == 403

    # Viewer cannot edit or resubmit
    assert viewer_client.patch(detail_url, {"legal_name": "Viewer Hack"}, format="json").status_code == 403
    assert viewer_client.post(resubmit_url, {}, format="json").status_code == 403

    # Validation: unsafe registration_number, non-HTTP website, control chars rejected
    assert owner_client.patch(detail_url, {"registration_number": "<script>123</script>"}, format="json").status_code == 400
    assert owner_client.patch(detail_url, {"website": "javascript:alert(1)"}, format="json").status_code == 400
    assert owner_client.patch(detail_url, {"website": "ftp://everest.np"}, format="json").status_code == 400
    assert owner_client.patch(detail_url, {"contact_phone": "+9779800000000\n"}, format="json").status_code == 400

    # Valid update; client-forged verification_status is ignored
    res = owner_client.patch(
        detail_url,
        {
            "legal_name": "Everest Labs Pvt. Ltd.",
            "registration_number": "PAN-601234567",
            "website": "https://everestlabs.com.np",
            "verification_status": OrganizationVerificationStatus.VERIFIED,
        },
        format="json",
    )
    assert res.status_code == 200
    assert res.json()["verification_status"] == OrganizationVerificationStatus.PENDING
    assert res.json()["registration_number"] == "PAN-601234567"

    # Reject -> owner can resubmit -> back to PENDING
    reject_organization(organization_id=org.id, actor=superadmin, reason="Please clarify legal entity.")
    resubmit_res = owner_client.post(resubmit_url, {"note": "Added PAN number."}, format="json")
    assert resubmit_res.status_code == 200
    assert resubmit_res.json()["verification_status"] == OrganizationVerificationStatus.PENDING

    # Approve -> public job serializer MUST NOT expose registration_number or internal verification metadata
    approve_organization(organization_id=org.id, actor=superadmin)
    cat = _create_category("software-privacy")
    job = _create_remote_job(org=org, actor=owner, category=cat)
    submit_job_for_publication(job=job, actor=owner)

    pub_res = APIClient().get(reverse("public-job-detail", args=[job.slug]))
    assert pub_res.status_code == 200
    pub_org = pub_res.json()["organization"]
    assert "registration_number" not in pub_org
    assert "rejection_reason" not in pub_org
    assert "suspension_reason" not in pub_org
    assert "PAN-601234567" not in pub_res.content.decode("utf-8")

    # Suspend -> owner cannot edit profile or resubmit
    suspend_organization(organization_id=org.id, actor=superadmin, reason="Fraud investigation hold.")
    assert owner_client.patch(detail_url, {"legal_name": "Changed"}, format="json").status_code == 400
    assert owner_client.post(resubmit_url, {}, format="json").status_code == 400


@pytest.mark.django_db
def test_public_visibility_categories_applications_and_job_preservation():
    superadmin = _create_user(
        email="superadmin-vis@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-vis@gantav.np")
    seeker = _create_user(email="seeker-vis@gantav.np", role=UserRole.JOB_SEEKER)
    JobSeekerProfile.objects.create(user=seeker, full_name="Sita Gurung")

    org, _ = _create_org_with_member(
        name="Pokhara Digital",
        slug="pokhara-digital",
        user=owner,
        status=OrganizationVerificationStatus.VERIFIED,
    )
    cat = _create_category("vis-engineering")

    pub_job = _create_remote_job(org=org, actor=owner, category=cat, title="Published Role")
    submit_job_for_publication(job=pub_job, actor=owner)

    paused_job = _create_remote_job(org=org, actor=owner, category=cat, title="Paused Role")
    submit_job_for_publication(job=paused_job, actor=owner)
    pause_job_posting(job=paused_job, actor=owner)

    closed_job = _create_remote_job(org=org, actor=owner, category=cat, title="Closed Role")
    submit_job_for_publication(job=closed_job, actor=owner)
    close_job_posting(job=closed_job, actor=owner)

    expiring_job = _create_remote_job(org=org, actor=owner, category=cat, title="Expiring Role")
    submit_job_for_publication(job=expiring_job, actor=owner)

    anon = APIClient()
    # Verified org: 2 published jobs visible in search, detail, and category counts
    assert anon.get(reverse("public-job-detail", args=[pub_job.slug])).status_code == 200
    cats = anon.get(reverse("public-job-categories")).json()
    cat_entry = next(c for c in cats if c["slug"] == "vis-engineering")
    assert cat_entry["published_jobs_count"] == 2

    # Suspend org -> jobs immediately hidden from search, detail, category counts, and applications
    suspend_organization(organization_id=org.id, actor=superadmin, reason="Compliance suspension.")
    assert anon.get(reverse("public-job-detail", args=[pub_job.slug])).status_code == 404
    search_ids = [item["id"] for item in anon.get(reverse("public-job-list")).json()["results"]]
    assert str(pub_job.id) not in search_ids
    cats_suspended = anon.get(reverse("public-job-categories")).json()
    assert next(c for c in cats_suspended if c["slug"] == "vis-engineering")["published_jobs_count"] == 0

    with pytest.raises(ApplicationEligibilityError):
        submit_application(candidate_user=seeker, job=pub_job)

    # Employer-paused and closed statuses are preserved; overdue job still expires during suspension
    JobPosting.objects.filter(pk=expiring_job.pk).update(expires_at=timezone.now() - timedelta(hours=1))
    expired_count = expire_overdue_jobs()
    assert expired_count >= 1
    expiring_job.refresh_from_db()
    assert expiring_job.status == JobStatus.EXPIRED

    # Reinstate -> only non-expired PUBLISHED job becomes visible again; PAUSED/CLOSED/EXPIRED remain untouched
    reinstate_organization(organization_id=org.id, actor=superadmin)
    pub_job.refresh_from_db()
    paused_job.refresh_from_db()
    closed_job.refresh_from_db()
    expiring_job.refresh_from_db()
    assert pub_job.status == JobStatus.PUBLISHED
    assert paused_job.status == JobStatus.PAUSED
    assert closed_job.status == JobStatus.CLOSED
    assert expiring_job.status == JobStatus.EXPIRED

    assert anon.get(reverse("public-job-detail", args=[pub_job.slug])).status_code == 200
    assert anon.get(reverse("public-job-detail", args=[paused_job.slug])).status_code == 404
    assert anon.get(reverse("public-job-detail", args=[expiring_job.slug])).status_code == 404


@pytest.mark.django_db
def test_django_admin_superadmin_only_and_service_actions():
    staff_only = _create_user(
        email="staff-only@gantav.np",
        role=UserRole.EMPLOYER,
        is_staff=True,
        is_superuser=False,
    )
    superadmin = _create_user(
        email="superadmin-adm@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-adm@gantav.np")
    org, _ = _create_org_with_member(name="Admin Test Org", slug="admin-test-org", user=owner)

    changelist_url = reverse("admin:employers_employerorganization_changelist")
    delete_url = reverse("admin:employers_employerorganization_delete", args=[org.id])
    audit_changelist = reverse("admin:employers_employerorganizationauditlog_changelist")

    # Ordinary is_staff=True user is denied (403)
    staff_client = Client()
    staff_client.force_login(staff_only)
    assert staff_client.get(changelist_url).status_code == 403
    assert staff_client.get(audit_changelist).status_code == 403

    # Active SUPERADMIN can view changelist, cannot delete, and actions call services with request.user
    admin_client = Client()
    admin_client.force_login(superadmin)
    assert admin_client.get(changelist_url).status_code == 200
    assert admin_client.get(delete_url).status_code == 403

    # Approve action
    res = admin_client.post(
        changelist_url,
        {"action": "approve_selected_organizations", "_selected_action": [str(org.id)]},
        follow=True,
    )
    assert res.status_code == 200
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.VERIFIED
    assert EmployerOrganizationAuditLog.objects.filter(
        organization=org,
        action=OrganizationAuditAction.APPROVE,
        actor=superadmin,
    ).exists()

    # Suspend action with mandatory confirmation reason
    confirm_page = admin_client.post(
        changelist_url,
        {"action": "suspend_selected_organizations", "_selected_action": [str(org.id)]},
    )
    assert confirm_page.status_code == 200
    assert b"Confirm Suspension" in confirm_page.content

    applied = admin_client.post(
        changelist_url,
        {
            "action": "suspend_selected_organizations",
            "_selected_action": [str(org.id)],
            "apply": "1",
            "reason": "Suspended via Django Admin moderation.",
        },
        follow=True,
    )
    assert applied.status_code == 200
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.SUSPENDED
    assert org.suspension_reason == "Suspended via Django Admin moderation."


@pytest.mark.django_db
def test_outbox_strict_target_constraint_and_moderation_notifications():
    superadmin = _create_user(
        email="superadmin-outbox@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-outbox@gantav.np")
    suppressed_admin = _create_user(email="suppressed-admin@gantav.np")
    recruiter = _create_user(email="recruiter-outbox@gantav.np")

    org, _ = _create_org_with_member(name="Outbox Corp", slug="outbox-corp", user=owner)
    EmployerMembership.objects.create(user=suppressed_admin, organization=org, role=MembershipRole.ADMIN, is_active=True)
    EmployerMembership.objects.create(user=recruiter, organization=org, role=MembershipRole.RECRUITER, is_active=True)

    # Opt-out optional preferences — mandatory moderation notifications must still deliver
    NotificationPreference.objects.create(
        user=owner,
        email_new_applications=False,
        email_application_updates=False,
    )
    EmailSuppression.objects.create(
        email=suppressed_admin.email,
        reason=SuppressionReason.HARD_BOUNCE,
        is_active=True,
    )

    # DB constraint rejects targetless and mismatched rows
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ApplicationOutboxEvent.objects.create(
                event_type=OutboxEventType.ORGANIZATION_APPROVED,
                dedupe_key="invalid-targetless",
            )

    cat = _create_category("outbox-cat")
    job = _create_remote_job(org=org, actor=recruiter, category=cat)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ApplicationOutboxEvent.objects.create(
                event_type=OutboxEventType.ORGANIZATION_APPROVED,
                dedupe_key="invalid-multi-target",
                organization=org,
                job=job,
            )

    # Approve org -> outbox event created & processed
    approve_organization(organization_id=org.id, actor=superadmin)
    org_event = ApplicationOutboxEvent.objects.get(
        organization=org,
        event_type=OutboxEventType.ORGANIZATION_APPROVED,
    )
    assert org_event.application_id is None
    assert org_event.job_id is None

    claimed = claim_due_outbox_events(batch_size=10, worker_id="test-worker-722")
    assert org_event.id in claimed
    assert process_claimed_outbox_event(org_event.id, expected_worker_id="test-worker-722") == "SENT"

    deliveries = {
        d.recipient_user_id: d.status
        for d in NotificationDelivery.objects.filter(outbox_event=org_event)
    }
    assert deliveries[owner.id] == NotificationDeliveryStatus.SENT
    assert deliveries[suppressed_admin.id] == NotificationDeliveryStatus.SUPPRESSED
    assert recruiter.id not in deliveries  # Org events notify OWNER + ADMIN only

    # Job moderation event includes OWNER/ADMIN + active job creator (recruiter)
    submit_job_for_publication(job=job, actor=recruiter, force_manual_review=True)
    approve_job_posting(job=job, admin_user=superadmin)
    job_event = ApplicationOutboxEvent.objects.get(
        job=job,
        event_type=OutboxEventType.JOB_MODERATION_APPROVED,
    )
    claimed_job = claim_due_outbox_events(batch_size=10, worker_id="test-worker-722-job")
    assert job_event.id in claimed_job
    assert process_claimed_outbox_event(job_event.id, expected_worker_id="test-worker-722-job") == "SENT"

    job_deliveries = {
        d.recipient_user_id: d.status
        for d in NotificationDelivery.objects.filter(outbox_event=job_event)
    }
    assert job_deliveries[owner.id] == NotificationDeliveryStatus.SENT
    assert job_deliveries[recruiter.id] == NotificationDeliveryStatus.SENT


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrency_approve_vs_suspend_and_job_and_application_races():
    """Real multi-connection PostgreSQL concurrency tests verifying canonical lock order."""
    assert connection.vendor == "postgresql"

    superadmin = _create_user(
        email="superadmin-race@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-race@gantav.np")
    seeker = _create_user(email="seeker-race@gantav.np", role=UserRole.JOB_SEEKER)
    profile = JobSeekerProfile.objects.create(user=seeker, full_name="Race Candidate")
    cat = _create_category("race-cat")

    # Race 1: approve_organization vs suspend_organization on PENDING org
    org1, _ = _create_org_with_member(name="Race Org 1", slug="race-org-1", user=owner)
    barrier1 = threading.Barrier(2)
    results1: list[str] = []

    def run_approve():
        close_old_connections()
        try:
            barrier1.wait(timeout=5)
            approve_organization(organization_id=org1.id, actor=superadmin)
            results1.append("approved")
        except EmployerTransitionError:
            results1.append("approve_rejected")
        finally:
            connections.close_all()

    def run_suspend1():
        close_old_connections()
        try:
            barrier1.wait(timeout=5)
            suspend_organization(organization_id=org1.id, actor=superadmin, reason="Concurrent suspension check.")
            results1.append("suspended")
        except EmployerTransitionError:
            results1.append("suspend_rejected")
        finally:
            connections.close_all()

    t1, t2 = threading.Thread(target=run_approve), threading.Thread(target=run_suspend1)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)
    org1.refresh_from_db()
    assert org1.verification_status == OrganizationVerificationStatus.SUSPENDED
    assert "suspended" in results1

    # Race 2: suspend_organization vs submit_job_for_publication on VERIFIED org
    org2, _ = _create_org_with_member(
        name="Race Org 2",
        slug="race-org-2",
        user=owner,
        status=OrganizationVerificationStatus.VERIFIED,
    )
    job2 = _create_remote_job(org=org2, actor=owner, category=cat, title="Race Job 2")
    barrier2 = threading.Barrier(2)
    errors2: list[Exception] = []

    def run_suspend2():
        close_old_connections()
        try:
            barrier2.wait(timeout=5)
            suspend_organization(organization_id=org2.id, actor=superadmin, reason="Suspend during publish.")
        except Exception as exc:
            errors2.append(exc)
        finally:
            connections.close_all()

    def run_submit2():
        close_old_connections()
        try:
            barrier2.wait(timeout=5)
            submit_job_for_publication(job=job2, actor=owner)
        except JobTransitionError:
            pass
        except Exception as exc:
            errors2.append(exc)
        finally:
            connections.close_all()

    t3, t4 = threading.Thread(target=run_suspend2), threading.Thread(target=run_submit2)
    t3.start()
    t4.start()
    t3.join(timeout=10)
    t4.join(timeout=10)
    assert errors2 == []
    org2.refresh_from_db()
    assert org2.verification_status == OrganizationVerificationStatus.SUSPENDED
    assert APIClient().get(reverse("public-job-detail", args=[job2.slug])).status_code == 404

    # Race 3: suspend_organization vs submit_application on VERIFIED org
    org3, _ = _create_org_with_member(
        name="Race Org 3",
        slug="race-org-3",
        user=owner,
        status=OrganizationVerificationStatus.VERIFIED,
    )
    job3 = _create_remote_job(org=org3, actor=owner, category=cat, title="Race Job 3")
    submit_job_for_publication(job=job3, actor=owner)
    barrier3 = threading.Barrier(2)
    errors3: list[Exception] = []

    def run_suspend3():
        close_old_connections()
        try:
            barrier3.wait(timeout=5)
            suspend_organization(organization_id=org3.id, actor=superadmin, reason="Suspend during apply.")
        except Exception as exc:
            errors3.append(exc)
        finally:
            connections.close_all()

    def run_apply3():
        close_old_connections()
        try:
            barrier3.wait(timeout=5)
            submit_application(candidate_user=seeker, job=job3)
        except ApplicationEligibilityError:
            pass
        except Exception as exc:
            errors3.append(exc)
        finally:
            connections.close_all()

    t5, t6 = threading.Thread(target=run_suspend3), threading.Thread(target=run_apply3)
    t5.start()
    t6.start()
    t5.join(timeout=10)
    t6.join(timeout=10)
    assert errors3 == []
    org3.refresh_from_db()
    assert org3.verification_status == OrganizationVerificationStatus.SUSPENDED

    # Race 4: suspend_organization vs verify_employer_cv_access_authorization (lock_for_update=True)
    org4, _ = _create_org_with_member(
        name="Race Org 4",
        slug="race-org-4",
        user=owner,
        status=OrganizationVerificationStatus.VERIFIED,
    )
    job4 = _create_remote_job(org=org4, actor=owner, category=cat, title="Race Job 4")
    submit_job_for_publication(job=job4, actor=owner)
    doc = CandidateDocument.objects.create(
        candidate_profile=profile,
        original_filename="cv.pdf",
        file_extension="pdf",
        mime_type="application/pdf",
        file_size_bytes=1024,
        sha256_checksum="a" * 64,
        storage_key=f"candidates/{profile.id}/cv-race4.pdf",
        status=DocumentStatus.ACTIVE,
        scan_status=ScanStatus.CLEAN,
    )
    app4 = submit_application(
        candidate_user=seeker,
        job=job4,
        document=doc,
        cv_consent_accepted=True,
        consent_text="I consent to share my CV for this role.",
    )
    barrier4 = threading.Barrier(2)
    errors4: list[Exception] = []

    def run_suspend4():
        close_old_connections()
        try:
            barrier4.wait(timeout=5)
            suspend_organization(organization_id=org4.id, actor=superadmin, reason="Suspend during CV check.")
        except Exception as exc:
            errors4.append(exc)
        finally:
            connections.close_all()

    def run_cv_auth4():
        close_old_connections()
        try:
            barrier4.wait(timeout=5)
            with transaction.atomic():
                verify_employer_cv_access_authorization(
                    user=owner,
                    application=app4,
                    lock_for_update=True,
                )
        except ApplicationPermissionError:
            pass
        except Exception as exc:
            errors4.append(exc)
        finally:
            connections.close_all()

    t7, t8 = threading.Thread(target=run_suspend4), threading.Thread(target=run_cv_auth4)
    t7.start()
    t8.start()
    t7.join(timeout=10)
    t8.join(timeout=10)
    assert errors4 == []
    org4.refresh_from_db()
    assert org4.verification_status == OrganizationVerificationStatus.SUSPENDED


@pytest.mark.django_db
def test_outbox_rejected_suspended_moderation_and_application_suppression(caplog):
    superadmin = _create_user(
        email="superadmin-remed@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-remed@gantav.np")
    unverified_admin = _create_user(email="unverified-remed@gantav.np", verified=False)
    suspended_user_admin = _create_user(email="suspended-user-remed@gantav.np")
    suspended_user_admin.account_status = AccountStatus.SUSPENDED
    suspended_user_admin.save(update_fields=["account_status", "updated_at"])
    suppressed_admin = _create_user(email="suppressed-remed@gantav.np")
    recruiter = _create_user(email="recruiter-remed@gantav.np")

    org, _ = _create_org_with_member(name="Remed Corp", slug="remed-corp", user=owner)
    EmployerMembership.objects.create(user=unverified_admin, organization=org, role=MembershipRole.ADMIN, is_active=True)
    EmployerMembership.objects.create(user=suspended_user_admin, organization=org, role=MembershipRole.ADMIN, is_active=True)
    EmployerMembership.objects.create(user=suppressed_admin, organization=org, role=MembershipRole.ADMIN, is_active=True)
    EmployerMembership.objects.create(user=recruiter, organization=org, role=MembershipRole.RECRUITER, is_active=True)
    EmailSuppression.objects.create(
        email=suppressed_admin.email,
        reason=SuppressionReason.HARD_BOUNCE,
        is_active=True,
    )

    # 1. ORGANIZATION_REJECTED must deliver to active verified usable OWNER (and mark suppressed ADMIN SUPPRESSED)
    reject_organization(
        organization_id=org.id,
        actor=superadmin,
        reason="Missing legal registration clarity.",
    )
    rej_event = ApplicationOutboxEvent.objects.get(
        organization=org,
        event_type=OutboxEventType.ORGANIZATION_REJECTED,
    )
    claimed = claim_due_outbox_events(batch_size=10, worker_id="w-rej")
    assert rej_event.id in claimed
    assert process_claimed_outbox_event(rej_event.id, expected_worker_id="w-rej") == "SENT"

    rej_deliveries = {
        d.recipient_user_id: d.status
        for d in NotificationDelivery.objects.filter(outbox_event=rej_event)
    }
    assert rej_deliveries == {
        owner.id: NotificationDeliveryStatus.SENT,
        suppressed_admin.id: NotificationDeliveryStatus.SUPPRESSED,
    }
    assert unverified_admin.id not in rej_deliveries
    assert suspended_user_admin.id not in rej_deliveries

    # 2. JOB_MODERATION_REJECTED on a REJECTED org still delivers to OWNER + job creator
    cat = _create_category("remed-cat")
    job = _create_remote_job(org=org, actor=recruiter, category=cat, title="Remediation Role")
    JobPosting.objects.filter(pk=job.pk).update(status=JobStatus.PENDING_REVIEW)
    job.refresh_from_db()
    reject_job_posting(job=job, admin_user=superadmin, reason="Insufficient role details.")
    job_rej_event = ApplicationOutboxEvent.objects.get(
        job=job,
        event_type=OutboxEventType.JOB_MODERATION_REJECTED,
    )
    claimed_j = claim_due_outbox_events(batch_size=10, worker_id="w-job-rej")
    assert job_rej_event.id in claimed_j
    assert process_claimed_outbox_event(job_rej_event.id, expected_worker_id="w-job-rej") == "SENT"
    job_rej_deliveries = {
        d.recipient_user_id: d.status
        for d in NotificationDelivery.objects.filter(outbox_event=job_rej_event)
    }
    assert job_rej_deliveries[owner.id] == NotificationDeliveryStatus.SENT
    assert job_rej_deliveries[recruiter.id] == NotificationDeliveryStatus.SENT

    # 3. ORGANIZATION_SUSPENDED delivers to eligible OWNER
    suspend_organization(
        organization_id=org.id,
        actor=superadmin,
        reason="Compliance investigation hold.",
    )
    susp_event = ApplicationOutboxEvent.objects.get(
        organization=org,
        event_type=OutboxEventType.ORGANIZATION_SUSPENDED,
    )
    claimed_s = claim_due_outbox_events(batch_size=10, worker_id="w-susp")
    assert susp_event.id in claimed_s
    assert process_claimed_outbox_event(susp_event.id, expected_worker_id="w-susp") == "SENT"
    susp_deliveries = {
        d.recipient_user_id: d.status
        for d in NotificationDelivery.objects.filter(outbox_event=susp_event)
    }
    assert susp_deliveries[owner.id] == NotificationDeliveryStatus.SENT

    # 4. Delayed APPLICATION_SUBMITTED produces 0 employer deliveries for SUSPENDED org
    seeker = _create_user(email="seeker-remed@gantav.np", role=UserRole.JOB_SEEKER)
    seeker_profile = JobSeekerProfile.objects.create(user=seeker, full_name="Bikash Thapa")
    app = JobApplication.objects.create(
        job=job,
        candidate_profile=seeker_profile,
        status=ApplicationStatus.SUBMITTED,
    )
    app_event = ApplicationOutboxEvent.objects.create(
        application=app,
        event_type=OutboxEventType.APPLICATION_SUBMITTED,
        dedupe_key=f"app-delayed-susp-{app.id}",
    )
    claimed_a = claim_due_outbox_events(batch_size=10, worker_id="w-app-susp")
    assert app_event.id in claimed_a
    assert process_claimed_outbox_event(app_event.id, expected_worker_id="w-app-susp") == "SENT"
    app_recipient_ids = set(
        NotificationDelivery.objects.filter(outbox_event=app_event).values_list(
            "recipient_user_id", flat=True
        )
    )
    assert owner.id not in app_recipient_ids
    assert recruiter.id not in app_recipient_ids
    assert seeker.id in app_recipient_ids

    # 5. Zero-recipient moderation event logs operational warning without exposing emails or reasons
    EmployerMembership.objects.filter(organization=org).update(is_active=False)
    reinstate_organization(organization_id=org.id, actor=superadmin, reason="Secret internal note 12345")
    reinst_event = ApplicationOutboxEvent.objects.get(
        organization=org,
        event_type=OutboxEventType.ORGANIZATION_REINSTATED,
    )
    claimed_r = claim_due_outbox_events(batch_size=10, worker_id="w-zero")
    assert reinst_event.id in claimed_r
    with caplog.at_level("WARNING", logger="apps.notifications.outbox"):
        assert process_claimed_outbox_event(reinst_event.id, expected_worker_id="w-zero") == "SENT"
    assert any("resolved 0 eligible recipients" in rec.message for rec in caplog.records)
    combined_logs = " ".join(rec.message for rec in caplog.records)
    assert owner.email not in combined_logs
    assert "Secret internal note 12345" not in combined_logs


@pytest.mark.django_db
def test_suspended_and_rejected_job_operations_option_a():
    superadmin = _create_user(
        email="superadmin-opt-a@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-opt-a@gantav.np")
    org, _ = _create_org_with_member(
        name="Option A Org",
        slug="option-a-org",
        user=owner,
        status=OrganizationVerificationStatus.VERIFIED,
    )
    cat = _create_category("opt-a-cat")
    job = _create_remote_job(org=org, actor=owner, category=cat, title="Option A Engineer")
    submit_job_for_publication(job=job, actor=owner)

    owner_client = APIClient()
    owner_client.force_authenticate(user=owner)

    # REJECTED org cannot duplicate
    reject_organization(organization_id=org.id, actor=superadmin, reason="Rejected for policy check.")
    jobs_before = JobPosting.objects.filter(organization=org).count()
    dup_rej = owner_client.post(reverse("employer-job-duplicate", args=[job.id]))
    assert dup_rej.status_code == 400
    assert JobPosting.objects.filter(organization=org).count() == jobs_before

    # SUSPENDED org cannot duplicate (HTTP 400, zero drafts created)
    suspend_organization(organization_id=org.id, actor=superadmin, reason="Suspended for policy check.")
    dup_susp = owner_client.post(reverse("employer-job-duplicate", args=[job.id]))
    assert dup_susp.status_code == 400
    assert JobPosting.objects.filter(organization=org).count() == jobs_before

    # Option A: SUSPENDED org CAN pause, close, and archive existing jobs while staying hidden publicly
    pause_res = owner_client.post(reverse("employer-job-pause", args=[job.id]), {"reason": "Holding"}, format="json")
    assert pause_res.status_code == 200
    assert pause_res.json()["status"] == JobStatus.PAUSED
    assert APIClient().get(reverse("public-job-detail", args=[job.slug])).status_code == 404

    close_res = owner_client.post(reverse("employer-job-close", args=[job.id]), {"reason": "Filled"}, format="json")
    assert close_res.status_code == 200
    assert close_res.json()["status"] == JobStatus.CLOSED

    archive_res = owner_client.post(reverse("employer-job-archive", args=[job.id]))
    assert archive_res.status_code == 200
    assert archive_res.json()["status"] == JobStatus.ARCHIVED


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrency_suspend_vs_duplicate_job():
    """Real multi-connection PostgreSQL race: suspend_organization vs duplicate_job_posting."""
    assert connection.vendor == "postgresql"

    superadmin = _create_user(
        email="superadmin-dup-race@gantav.np",
        role=UserRole.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    owner = _create_user(email="owner-dup-race@gantav.np")
    org, _ = _create_org_with_member(
        name="Dup Race Org",
        slug="dup-race-org",
        user=owner,
        status=OrganizationVerificationStatus.VERIFIED,
    )
    cat = _create_category("dup-race-cat")
    job = _create_remote_job(org=org, actor=owner, category=cat, title="Dup Race Job")

    barrier = threading.Barrier(2)
    errors: list[Exception] = []
    outcomes: list[str] = []

    def run_suspend():
        close_old_connections()
        try:
            barrier.wait(timeout=5)
            suspend_organization(
                organization_id=org.id,
                actor=superadmin,
                reason="Suspend concurrent with duplicate.",
            )
            outcomes.append("suspended")
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    def run_duplicate():
        close_old_connections()
        try:
            barrier.wait(timeout=5)
            duplicate_job_posting(job=job, actor=owner)
            outcomes.append("duplicated")
        except JobTransitionError:
            outcomes.append("duplicate_blocked")
        except Exception as exc:
            errors.append(exc)
        finally:
            connections.close_all()

    t1, t2 = threading.Thread(target=run_suspend), threading.Thread(target=run_duplicate)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert errors == []
    assert "suspended" in outcomes
    org.refresh_from_db()
    assert org.verification_status == OrganizationVerificationStatus.SUSPENDED
    if "duplicate_blocked" in outcomes:
        assert JobPosting.objects.filter(organization=org).count() == 1
    else:
        assert "duplicated" in outcomes
        assert JobPosting.objects.filter(organization=org).count() == 2

