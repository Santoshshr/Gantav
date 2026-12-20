"""Comprehensive tests for Phase 7.2.3 Employer Team Invitations & Membership."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User, UserRole
from apps.applications.constants import OutboxEventStatus, OutboxEventType
from apps.applications.models import ApplicationOutboxEvent
from apps.employers.models import (
    EmployerInvitation,
    EmployerInvitationStatus,
    EmployerMembership,
    EmployerMembershipAuditLog,
    EmployerOrganization,
    MembershipAuditAction,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.employers.outbox_delivery import deliver_employer_invitation_outbox_event
from apps.employers.token_crypto import decrypt_token_from_outbox, encrypt_token_for_outbox


@pytest.fixture
def owner_user(db):
    return User.objects.create_user(
        email="owner@acme.np",
        password="StrongPassword123!",
        full_name="Acme Owner",
        role=UserRole.EMPLOYER,
        is_email_verified=True,
    )


@pytest.fixture
def invitee_employer(db):
    return User.objects.create_user(
        email="recruiter@acme.np",
        password="StrongPassword123!",
        full_name="Acme Recruiter",
        role=UserRole.EMPLOYER,
        is_email_verified=True,
    )


@pytest.fixture
def unverified_employer(db):
    return User.objects.create_user(
        email="unverified@acme.np",
        password="StrongPassword123!",
        full_name="Unverified Employer",
        role=UserRole.EMPLOYER,
        is_email_verified=False,
    )


@pytest.fixture
def seeker_user(db):
    return User.objects.create_user(
        email="seeker@acme.np",
        password="StrongPassword123!",
        full_name="Job Seeker",
        role=UserRole.JOB_SEEKER,
        is_email_verified=True,
    )


@pytest.fixture
def superadmin_user(db):
    return User.objects.create_superuser(
        email="admin@gantav.test",
        password="StrongPassword123!",
        full_name="Super Admin",
        role=UserRole.SUPERADMIN,
        is_email_verified=True,
    )


@pytest.fixture
def verified_org(db, owner_user):
    org = EmployerOrganization.objects.create(
        name="Acme Nepal",
        slug="acme-nepal",
        verification_status=OrganizationVerificationStatus.VERIFIED,
        verified_at=timezone.now(),
    )
    EmployerMembership.objects.create(
        user=owner_user, organization=org, role=MembershipRole.OWNER, is_active=True
    )
    return org


@pytest.mark.django_db
class TestTokenCryptoAndOutboxConfidentiality:
    def test_encrypt_decrypt_roundtrip_and_tamper_rejection(self):
        raw = "secret-token-value-1234567890"
        enc = encrypt_token_for_outbox(raw)
        assert raw not in enc
        assert decrypt_token_from_outbox(enc) == raw
        tampered = enc[:-2] + ("AA" if not enc.endswith("AA") else "BB")
        with pytest.raises(ValueError):
            decrypt_token_from_outbox(tampered)

    def test_outbox_stores_encrypted_token_and_scrubs_after_delivery(self, owner_user, verified_org):
        client = APIClient()
        client.force_authenticate(user=owner_user)

        resp = client.post(
            f"/api/v1/profiles/employer/organizations/{verified_org.id}/invitations/",
            {"email": "Recruiter@Acme.NP ", "role": MembershipRole.RECRUITER},
            format="json",
        )
        assert resp.status_code == 201
        assert "token" not in resp.data
        assert "token_hash" not in resp.data

        event = ApplicationOutboxEvent.objects.get(
            organization=verified_org, event_type=OutboxEventType.EMPLOYER_INVITATION_SENT
        )
        assert "encrypted_token" in event.payload
        raw_token = decrypt_token_from_outbox(event.payload["encrypted_token"])
        assert raw_token not in str(event.payload)

        with patch("apps.employers.outbox_delivery.send_transactional_email") as mock_send:
            delivered = deliver_employer_invitation_outbox_event(event)
            assert delivered is True
            mock_send.assert_called_once()
            assert f"#token={raw_token}" in mock_send.call_args.kwargs["text_body"]

        event.refresh_from_db()
        assert event.status == OutboxEventStatus.SENT
        assert "encrypted_token" not in event.payload


@pytest.mark.django_db
class TestInvitationLifecycleAndAcceptancePolicy:
    def _create_and_extract_token(self, owner_user, org, email, role=MembershipRole.RECRUITER):
        client = APIClient()
        client.force_authenticate(user=owner_user)
        resp = client.post(
            f"/api/v1/profiles/employer/organizations/{org.id}/invitations/",
            {"email": email, "role": role},
            format="json",
        )
        assert resp.status_code == 201
        inv_id = resp.data["id"]
        event = ApplicationOutboxEvent.objects.filter(
            organization=org,
            event_type=OutboxEventType.EMPLOYER_INVITATION_SENT,
            payload__invitation_id=inv_id,
        ).latest("created_at")
        raw_token = decrypt_token_from_outbox(event.payload["encrypted_token"])
        return inv_id, raw_token

    def test_valid_acceptance_duplicate_prevention_and_replay_rejection(
        self, owner_user, invitee_employer, verified_org
    ):
        inv_id, raw_token = self._create_and_extract_token(
            owner_user, verified_org, invitee_employer.email
        )

        # Duplicate pending invitation rejected
        owner_client = APIClient()
        owner_client.force_authenticate(user=owner_user)
        dup = owner_client.post(
            f"/api/v1/profiles/employer/organizations/{verified_org.id}/invitations/",
            {"email": invitee_employer.email, "role": MembershipRole.VIEWER},
            format="json",
        )
        assert dup.status_code == 409

        # Verified EMPLOYER with matching email accepts
        inv_client = APIClient()
        inv_client.force_authenticate(user=invitee_employer)
        accept = inv_client.post(
            "/api/v1/profiles/employer/invitations/accept/",
            {"token": raw_token},
            format="json",
        )
        assert accept.status_code == 200
        assert accept.data["membership"]["role"] == MembershipRole.RECRUITER

        # Replay of used token fails
        replay = inv_client.post(
            "/api/v1/profiles/employer/invitations/accept/",
            {"token": raw_token},
            format="json",
        )
        assert replay.status_code == 400

        inv = EmployerInvitation.objects.get(id=inv_id)
        assert inv.status == EmployerInvitationStatus.ACCEPTED

    def test_unverified_non_employer_and_email_mismatch_rejected(
        self, owner_user, unverified_employer, seeker_user, invitee_employer, verified_org
    ):
        _, token_unverified = self._create_and_extract_token(
            owner_user, verified_org, unverified_employer.email
        )
        c1 = APIClient()
        c1.force_authenticate(user=unverified_employer)
        assert (
            c1.post(
                "/api/v1/profiles/employer/invitations/accept/",
                {"token": token_unverified},
                format="json",
            ).status_code
            == 403
        )

        _, token_seeker = self._create_and_extract_token(
            owner_user, verified_org, seeker_user.email
        )
        c2 = APIClient()
        c2.force_authenticate(user=seeker_user)
        assert (
            c2.post(
                "/api/v1/profiles/employer/invitations/accept/",
                {"token": token_seeker},
                format="json",
            ).status_code
            == 403
        )

        # Mismatched verified employer cannot accept
        c3 = APIClient()
        c3.force_authenticate(user=invitee_employer)
        assert (
            c3.post(
                "/api/v1/profiles/employer/invitations/accept/",
                {"token": token_unverified},
                format="json",
            ).status_code
            == 403
        )

    def test_suspended_org_preserves_pending_and_allows_after_reinstatement(
        self, owner_user, invitee_employer, verified_org
    ):
        inv_id, raw_token = self._create_and_extract_token(
            owner_user, verified_org, invitee_employer.email
        )

        # Suspend org directly
        verified_org.verification_status = OrganizationVerificationStatus.SUSPENDED
        verified_org.suspended_at = timezone.now()
        verified_org.suspension_reason = "Audit review"
        verified_org.suspended_from_status = OrganizationVerificationStatus.VERIFIED
        verified_org.save()

        inv_client = APIClient()
        inv_client.force_authenticate(user=invitee_employer)
        blocked = inv_client.post(
            "/api/v1/profiles/employer/invitations/accept/",
            {"token": raw_token},
            format="json",
        )
        assert blocked.status_code == 409
        assert EmployerInvitation.objects.get(id=inv_id).status == EmployerInvitationStatus.PENDING

        # Reinstate org -> acceptance succeeds
        verified_org.verification_status = OrganizationVerificationStatus.VERIFIED
        verified_org.suspended_at = None
        verified_org.suspension_reason = ""
        verified_org.suspended_from_status = ""
        verified_org.save()

        ok = inv_client.post(
            "/api/v1/profiles/employer/invitations/accept/",
            {"token": raw_token},
            format="json",
        )
        assert ok.status_code == 200

    def test_resend_cooldown_rotation_max_limit_and_revoke(
        self, owner_user, invitee_employer, verified_org
    ):
        inv_id, first_token = self._create_and_extract_token(
            owner_user, verified_org, invitee_employer.email
        )
        owner_client = APIClient()
        owner_client.force_authenticate(user=owner_user)

        # Immediate resend blocked by 5-min cooldown
        too_soon = owner_client.post(
            f"/api/v1/profiles/employer/organizations/{verified_org.id}/invitations/{inv_id}/resend/"
        )
        assert too_soon.status_code == 409

        # Advance last_sent_at beyond cooldown -> resend rotates token
        EmployerInvitation.objects.filter(id=inv_id).update(
            last_sent_at=timezone.now() - timedelta(minutes=10)
        )
        resent = owner_client.post(
            f"/api/v1/profiles/employer/organizations/{verified_org.id}/invitations/{inv_id}/resend/"
        )
        assert resent.status_code == 200
        assert resent.data["resend_count"] == 1

        # Old token no longer valid
        inv_client = APIClient()
        inv_client.force_authenticate(user=invitee_employer)
        assert (
            inv_client.post(
                "/api/v1/profiles/employer/invitations/accept/",
                {"token": first_token},
                format="json",
            ).status_code
            == 400
        )

        # Revoke invalidates invitation
        revoked = owner_client.post(
            f"/api/v1/profiles/employer/organizations/{verified_org.id}/invitations/{inv_id}/revoke/"
        )
        assert revoked.status_code == 200
        assert revoked.data["status"] == EmployerInvitationStatus.REVOKED


@pytest.mark.django_db
class TestRolePermissionsLastOwnerAndAdminView:
    def test_last_owner_protection_and_admin_restrictions(
        self, owner_user, invitee_employer, superadmin_user, verified_org
    ):
        owner_client = APIClient()
        owner_client.force_authenticate(user=owner_user)

        # Last owner cannot leave
        leave_blocked = owner_client.post(
            f"/api/v1/profiles/employer/organizations/{verified_org.id}/leave/"
        )
        assert leave_blocked.status_code == 409

        # Add ADMIN member
        admin_mem = EmployerMembership.objects.create(
            user=invitee_employer,
            organization=verified_org,
            role=MembershipRole.ADMIN,
            is_active=True,
        )
        admin_client = APIClient()
        admin_client.force_authenticate(user=invitee_employer)

        # ADMIN cannot invite ADMIN or OWNER
        assert (
            admin_client.post(
                f"/api/v1/profiles/employer/organizations/{verified_org.id}/invitations/",
                {"email": "other@acme.np", "role": MembershipRole.ADMIN},
                format="json",
            ).status_code
            == 403
        )
        # ADMIN can invite RECRUITER
        assert (
            admin_client.post(
                f"/api/v1/profiles/employer/organizations/{verified_org.id}/invitations/",
                {"email": "newrec@acme.np", "role": MembershipRole.RECRUITER},
                format="json",
            ).status_code
            == 201
        )

        # Owner can remove ADMIN (soft deactivate)
        removed = owner_client.delete(
            f"/api/v1/profiles/employer/organizations/{verified_org.id}/members/{admin_mem.id}/"
        )
        assert removed.status_code == 200
        admin_mem.refresh_from_db()
        assert admin_mem.is_active is False

        # Superadmin read-only team view works
        sa_client = APIClient()
        sa_client.force_authenticate(user=superadmin_user)
        sa_resp = sa_client.get(f"/api/v1/admin/employers/{verified_org.id}/team/")
        assert sa_resp.status_code == 200
        assert len(sa_resp.data["members"]) == 1
        assert EmployerMembershipAuditLog.objects.filter(
            organization=verified_org, action=MembershipAuditAction.MEMBER_REMOVED
        ).exists()




@pytest.mark.django_db
class TestPhase7231Remediations:
    def test_f01_real_outbox_consumer_dispatches_and_scrubs_invitation(self, owner_user, verified_org):
        from apps.notifications.outbox import drain_application_outbox

        client = APIClient()
        client.force_authenticate(user=owner_user)
        resp = client.post(
            f"/api/v1/profiles/employer/organizations/{verified_org.id}/invitations/",
            {"email": "consumer@acme.np", "role": MembershipRole.RECRUITER},
            format="json",
        )
        assert resp.status_code == 201

        with patch("apps.employers.outbox_delivery.send_transactional_email") as mock_send:
            summary = drain_application_outbox(batch_size=10, worker_id="test-worker")
            assert summary["sent"] >= 1
            mock_send.assert_called_once()
            assert mock_send.call_args.kwargs["to_email"] == "consumer@acme.np"

        event = ApplicationOutboxEvent.objects.get(
            organization=verified_org, event_type=OutboxEventType.EMPLOYER_INVITATION_SENT
        )
        assert event.status == OutboxEventStatus.SENT
        assert "encrypted_token" not in event.payload

    def test_f02_throttling_configured_on_invitation_endpoints(self):
        from apps.employers.throttling import (
            EmployerInvitationAcceptThrottle,
            EmployerInvitationCreateThrottle,
            EmployerInvitationResendThrottle,
        )
        from apps.employers.views_team import (
            TeamInvitationAcceptView,
            TeamInvitationListCreateView,
            TeamInvitationResendView,
        )

        assert EmployerInvitationResendThrottle in TeamInvitationResendView.throttle_classes
        assert EmployerInvitationAcceptThrottle in TeamInvitationAcceptView.throttle_classes
        view = TeamInvitationListCreateView()
        view.request = type("Req", (), {"method": "POST"})()
        assert isinstance(view.get_throttles()[0], EmployerInvitationCreateThrottle)
        view.request = type("Req", (), {"method": "GET"})()
        assert view.get_throttles() == []

    def test_f04_django_admin_models_strictly_read_only(self, superadmin_user):
        from django.contrib import admin
        from django.test import RequestFactory

        rf = RequestFactory()
        req = rf.get("/admin/")
        req.user = superadmin_user

        inv_admin = admin.site._registry[EmployerInvitation]
        audit_admin = admin.site._registry[EmployerMembershipAuditLog]

        assert "token_hash" in (inv_admin.exclude or ())
        for ma in (inv_admin, audit_admin):
            assert ma.has_add_permission(req) is False
            assert ma.has_change_permission(req) is False
            assert ma.has_delete_permission(req) is False
