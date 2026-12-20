"""Tests for Superadmin overview, employer moderation, and audit log APIs."""
import uuid

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User, UserRole
from apps.employers.models import (
    EmployerOrganization,
    EmployerOrganizationAuditLog,
    OrganizationAuditAction,
    OrganizationVerificationStatus,
)


@pytest.fixture
def superadmin_user(db):
    return User.objects.create_superuser(
        email="superadmin@gantav.test",
        password="StrongPassword123!",
        full_name="Gantav Superadmin",
        role=UserRole.SUPERADMIN,
        is_email_verified=True,
    )


@pytest.fixture
def employer_user(db):
    return User.objects.create_user(
        email="employer@gantav.test",
        password="StrongPassword123!",
        full_name="Employer Owner",
        role=UserRole.EMPLOYER,
        is_email_verified=True,
    )


@pytest.fixture
def seeker_user(db):
    return User.objects.create_user(
        email="seeker@gantav.test",
        password="StrongPassword123!",
        full_name="Job Seeker",
        role=UserRole.JOB_SEEKER,
        is_email_verified=True,
    )


@pytest.fixture
def pending_org(db):
    return EmployerOrganization.objects.create(
        name="Himalaya Tech",
        slug="himalaya-tech",
        legal_name="",
        registration_number="",
        website="",
        verification_status=OrganizationVerificationStatus.PENDING,
    )


@pytest.mark.django_db
class TestAdminAccessControl:
    def test_unauthenticated_blocked(self, pending_org):
        client = APIClient()
        for url in [
            "/api/v1/admin/overview/",
            "/api/v1/admin/employers/",
            f"/api/v1/admin/employers/{pending_org.id}/",
            "/api/v1/admin/audit-logs/",
        ]:
            resp = client.get(url)
            assert resp.status_code in (401, 403), f"Expected 401/403 for {url}, got {resp.status_code}"

    def test_non_superadmin_forbidden(self, employer_user, seeker_user, pending_org):
        for user in (employer_user, seeker_user):
            client = APIClient()
            client.force_authenticate(user=user)
            assert client.get("/api/v1/admin/overview/").status_code == 403
            assert client.get("/api/v1/admin/employers/").status_code == 403
            assert client.post(f"/api/v1/admin/employers/{pending_org.id}/approve/", {}).status_code == 403
            assert client.get("/api/v1/admin/audit-logs/").status_code == 403


@pytest.mark.django_db
class TestAdminEmployerModerationAndAudit:
    def test_overview_metrics_and_list_filters(self, superadmin_user, pending_org):
        client = APIClient()
        client.force_authenticate(user=superadmin_user)

        overview = client.get("/api/v1/admin/overview/")
        assert overview.status_code == 200
        assert overview.data["metrics"]["total_organizations"] == 1
        assert overview.data["metrics"]["pending_verifications"] == 1

        listed = client.get("/api/v1/admin/employers/?verification_status=PENDING&q=Himalaya")
        assert listed.status_code == 200
        assert listed.data["count"] == 1
        assert listed.data["results"][0]["id"] == str(pending_org.id)

        bad_filter = client.get("/api/v1/admin/employers/?verification_status=INVALID")
        assert bad_filter.status_code == 400

        missing = client.get(f"/api/v1/admin/employers/{uuid.uuid4()}/")
        assert missing.status_code == 404

    def test_lifecycle_approve_suspend_reinstate_without_optional_fields(
        self, superadmin_user, pending_org
    ):
        client = APIClient()
        client.force_authenticate(user=superadmin_user)

        # Approve with empty legal_name, registration_number, website
        approve = client.post(
            f"/api/v1/admin/employers/{pending_org.id}/approve/",
            {"reason": "Verified manually"},
            format="json",
        )
        assert approve.status_code == 200
        assert approve.data["verification_status"] == OrganizationVerificationStatus.VERIFIED

        # Approving again is a 409 conflict
        dup_approve = client.post(
            f"/api/v1/admin/employers/{pending_org.id}/approve/",
            {},
            format="json",
        )
        assert dup_approve.status_code == 409

        # Suspend requires reason >= 5 chars
        bad_suspend = client.post(
            f"/api/v1/admin/employers/{pending_org.id}/suspend/",
            {"reason": "no"},
            format="json",
        )
        assert bad_suspend.status_code == 400

        suspend = client.post(
            f"/api/v1/admin/employers/{pending_org.id}/suspend/",
            {"reason": "Policy violation under investigation"},
            format="json",
        )
        assert suspend.status_code == 200
        assert suspend.data["verification_status"] == OrganizationVerificationStatus.SUSPENDED

        reinstate = client.post(
            f"/api/v1/admin/employers/{pending_org.id}/reinstate/",
            {"reason": "Investigation cleared"},
            format="json",
        )
        assert reinstate.status_code == 200
        assert reinstate.data["verification_status"] == OrganizationVerificationStatus.VERIFIED

        # Audit logs are read-only and recorded all 3 transitions
        logs = client.get(f"/api/v1/admin/audit-logs/?organization_id={pending_org.id}")
        assert logs.status_code == 200
        assert logs.data["count"] == 3
        assert {row["action"] for row in logs.data["results"]} == {
            OrganizationAuditAction.APPROVE,
            OrganizationAuditAction.SUSPEND,
            OrganizationAuditAction.REINSTATE,
        }
        assert client.post("/api/v1/admin/audit-logs/", {}).status_code == 405
        assert client.delete("/api/v1/admin/audit-logs/").status_code == 405
        assert EmployerOrganizationAuditLog.objects.filter(organization=pending_org).count() == 3

    def test_reject_requires_reason(self, superadmin_user, pending_org):
        client = APIClient()
        client.force_authenticate(user=superadmin_user)

        bad = client.post(
            f"/api/v1/admin/employers/{pending_org.id}/reject/",
            {"reason": "   "},
            format="json",
        )
        assert bad.status_code == 400

        ok = client.post(
            f"/api/v1/admin/employers/{pending_org.id}/reject/",
            {"reason": "Incomplete contact details"},
            format="json",
        )
        assert ok.status_code == 200
        assert ok.data["verification_status"] == OrganizationVerificationStatus.REJECTED

