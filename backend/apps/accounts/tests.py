"""Comprehensive Phase 3 authentication, RBAC, profile, CSRF, and security tests."""
import re
from datetime import timedelta

import pytest
import redis
from django.conf import settings
from django.core import mail
from django.core.cache import cache, caches
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, ActionToken, TokenPurpose, User, UserRole
from apps.accounts.services import create_action_token, hash_token
from apps.candidates.models import JobSeekerProfile
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    OrganizationVerificationStatus,
)

STRONG_PASSWORD = "Gantav!StrongPass2026"
NEW_PASSWORD = "Gantav!NewStrong2027"


def _extract_token_from_email(body: str) -> str:
    match = re.search(r"token=([A-Za-z0-9_\-]+)", body)
    assert match, f"Expected token in email body: {body}"
    return match.group(1)


@pytest.fixture(autouse=True)
def _clear_cache_and_mail(settings) -> None:
    cache.clear()
    mail.outbox.clear()
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.EMAIL_DELIVERY_BACKEND = "console"


@pytest.mark.django_db
def test_job_seeker_full_lifecycle_and_profile_update(django_capture_on_commit_callbacks) -> None:
    client = APIClient()

    # 1. Register job seeker (attempting role escalation via extra field must be ignored)
    with django_capture_on_commit_callbacks(execute=True):
        res = client.post(
            reverse("auth-register-job-seeker"),
            {
                "full_name": "Aarav Shrestha",
                "email": "  Aarav.Shrestha@Example.com ",
                "password": STRONG_PASSWORD,
                "password_confirm": STRONG_PASSWORD,
                "accept_terms": True,
                "role": "SUPERADMIN",
            },
            format="json",
        )
    assert res.status_code == 201
    assert res.json()["user"]["role"] == UserRole.JOB_SEEKER
    assert res.json()["user"]["email"] == "aarav.shrestha@example.com"
    assert res.json()["user"]["is_email_verified"] is False
    assert JobSeekerProfile.objects.filter(user__email="aarav.shrestha@example.com").exists()
    assert len(mail.outbox) == 1

    # 2. Verify email using single-use token (and confirm reuse is rejected)
    token = _extract_token_from_email(mail.outbox[0].body)
    verify_res = client.post(reverse("auth-email-verification"), {"token": token}, format="json")
    assert verify_res.status_code == 200

    reuse_res = client.post(reverse("auth-email-verification"), {"token": token}, format="json")
    assert reuse_res.status_code == 400

    # 3. Login and verify /me + session rotation
    login_res = client.post(
        reverse("auth-login"),
        {"email": "aarav.shrestha@example.com", "password": STRONG_PASSWORD},
        format="json",
    )
    assert login_res.status_code == 200
    assert login_res.json()["user"]["is_email_verified"] is True
    assert login_res.json()["user"]["account_status"] == AccountStatus.ACTIVE
    assert "sessionid" in client.cookies

    me_res = client.get(reverse("auth-me"))
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "aarav.shrestha@example.com"

    # 4. Read and update job seeker profile (role cannot be escalated)
    patch_res = client.patch(
        reverse("job-seeker-profile-me"),
        {
            "headline": "Full-Stack Python & Next.js Engineer",
            "summary": "Building reliable web applications in Kathmandu.",
            "current_location": "Kathmandu, Bagmati",
            "preferred_work_locations": ["Kathmandu", "Lalitpur", "Remote"],
            "experience_level": "MID",
            "employment_preference": "HYBRID",
            "preferred_employment_types": ["FULL_TIME", "CONTRACT"],
            "role": "SUPERADMIN",
        },
        format="json",
    )
    assert patch_res.status_code == 200
    body = patch_res.json()
    assert body["role"] == UserRole.JOB_SEEKER
    assert body["profile_completion"] == 100

    # 5. Logout invalidates session
    logout_res = client.post(reverse("auth-logout"))
    assert logout_res.status_code == 200
    assert client.get(reverse("auth-me")).status_code == 403


@pytest.mark.django_db
def test_employer_atomic_registration_and_tenant_isolation() -> None:
    client_a = APIClient()
    client_b = APIClient()

    # Register Employer A
    res_a = client_a.post(
        reverse("auth-register-employer"),
        {
            "full_name": "Sita Gurung",
            "email": "sita@himalayatech.com.np",
            "password": STRONG_PASSWORD,
            "password_confirm": STRONG_PASSWORD,
            "organization_name": "Himalaya Tech Pvt. Ltd.",
            "accept_terms": True,
        },
        format="json",
    )
    assert res_a.status_code == 201
    assert res_a.json()["user"]["role"] == UserRole.EMPLOYER
    assert len(res_a.json()["user"]["organizations"]) == 1
    org_a_id = res_a.json()["user"]["organizations"][0]["organization_id"]

    # Register Employer B with identical org name (slug collision must succeed atomically)
    res_b = client_b.post(
        reverse("auth-register-employer"),
        {
            "full_name": "Ramesh Adhikari",
            "email": "ramesh@otherhimalaya.com.np",
            "password": STRONG_PASSWORD,
            "password_confirm": STRONG_PASSWORD,
            "organization_name": "Himalaya Tech Pvt. Ltd.",
            "accept_terms": True,
        },
        format="json",
    )
    assert res_b.status_code == 201
    org_b_id = res_b.json()["user"]["organizations"][0]["organization_id"]
    assert org_a_id != org_b_id

    # Login Employer A (unverified initially: read allowed, write blocked until verified)
    assert (
        client_a.post(
            reverse("auth-login"),
            {"email": "sita@himalayatech.com.np", "password": STRONG_PASSWORD},
            format="json",
        ).status_code
        == 200
    )
    assert client_a.get(reverse("employer-profile-me")).status_code == 200
    assert (
        client_a.patch(
            reverse("employer-profile-me"),
            {"industry": "Blocked Before Verification"},
            format="json",
        ).status_code
        == 403
    )

    # Verify Employer A's email
    employer_a_user = User.objects.get(email="sita@himalayatech.com.np")
    employer_a_user.is_email_verified = True
    employer_a_user.account_status = AccountStatus.ACTIVE
    employer_a_user.save(update_fields=["is_email_verified", "account_status", "updated_at"])

    # Employer A can now update own org, but cannot change verification_status
    patch_own = client_a.patch(
        reverse("employer-profile-me"),
        {
            "industry": "Software Engineering",
            "headquarters_location": "Kathmandu",
            "verification_status": OrganizationVerificationStatus.VERIFIED,
        },
        format="json",
    )
    assert patch_own.status_code == 200
    assert patch_own.json()["industry"] == "Software Engineering"
    assert patch_own.json()["verification_status"] == OrganizationVerificationStatus.PENDING

    # Cross-organization isolation: Employer A cannot GET or PATCH Employer B's org by UUID
    assert client_a.get(reverse("employer-org-detail", args=[org_b_id])).status_code == 403
    assert (
        client_a.patch(
            reverse("employer-org-detail", args=[org_b_id]),
            {"name": "Hijacked Corp"},
            format="json",
        ).status_code
        == 403
    )

    # Employer cannot access job seeker profile endpoint
    assert client_a.get(reverse("job-seeker-profile-me")).status_code == 403

    # Viewer membership cannot PATCH own org
    viewer_user = User.objects.create_user(
        email="viewer@himalayatech.com.np",
        password=STRONG_PASSWORD,
        full_name="Viewer User",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    EmployerMembership.objects.create(
        user=viewer_user,
        organization=EmployerOrganization.objects.get(id=org_a_id),
        role=MembershipRole.VIEWER,
        is_active=True,
    )
    viewer_client = APIClient()
    viewer_client.post(
        reverse("auth-login"),
        {"email": "viewer@himalayatech.com.np", "password": STRONG_PASSWORD},
        format="json",
    )
    assert viewer_client.get(reverse("employer-profile-me")).status_code == 200
    assert viewer_client.patch(reverse("employer-profile-me"), {"industry": "Blocked"}, format="json").status_code == 403


@pytest.mark.django_db
def test_rbac_role_isolation_and_superadmin_protection() -> None:
    seeker = User.objects.create_user(
        email="seeker@example.com",
        password=STRONG_PASSWORD,
        full_name="Seeker One",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    employer = User.objects.create_user(
        email="employer@example.com",
        password=STRONG_PASSWORD,
        full_name="Employer One",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    superadmin = User.objects.create_superuser(
        email="admin@gantav.com",
        password=STRONG_PASSWORD,
        full_name="Gantav Superadmin",
    )

    # Unauthenticated blocked
    anon = APIClient()
    assert anon.get(reverse("auth-me")).status_code == 403
    assert anon.get(reverse("job-seeker-profile-me")).status_code == 403
    assert anon.get(reverse("employer-profile-me")).status_code == 403
    assert anon.get(reverse("auth-admin-check")).status_code == 403

    # Job seeker blocked from employer & superadmin
    seeker_client = APIClient()
    seeker_client.force_authenticate(user=seeker)
    assert seeker_client.get(reverse("employer-profile-me")).status_code == 403
    assert seeker_client.get(reverse("auth-admin-check")).status_code == 403

    # Employer blocked from job seeker & superadmin
    employer_client = APIClient()
    employer_client.force_authenticate(user=employer)
    assert employer_client.get(reverse("job-seeker-profile-me")).status_code == 403
    assert employer_client.get(reverse("auth-admin-check")).status_code == 403

    # Superadmin allowed on admin check
    admin_client = APIClient()
    admin_client.force_authenticate(user=superadmin)
    assert admin_client.get(reverse("auth-admin-check")).status_code == 200


@pytest.mark.django_db
def test_csrf_bootstrap_and_enforcement() -> None:
    User.objects.create_user(
        email="csrf@example.com",
        password=STRONG_PASSWORD,
        full_name="CSRF Tester",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    client = APIClient(enforce_csrf_checks=True)

    # 1. Bootstrap CSRF cookie & token
    csrf_res = client.get(reverse("auth-csrf"))
    assert csrf_res.status_code == 200
    csrf_token = csrf_res.json()["csrfToken"]
    assert csrf_token
    assert "csrftoken" in client.cookies

    # 2. Login with valid CSRF token
    login_res = client.post(
        reverse("auth-login"),
        {"email": "csrf@example.com", "password": STRONG_PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert login_res.status_code == 200

    # Refresh CSRF token (Django rotates CSRF token on login)
    new_csrf_res = client.get(reverse("auth-csrf"))
    new_csrf_token = new_csrf_res.json()["csrfToken"]

    # 3. Missing CSRF token on authenticated unsafe request MUST be rejected (403)
    rejected = client.patch(
        reverse("job-seeker-profile-me"),
        {"headline": "No CSRF"},
        format="json",
    )
    assert rejected.status_code == 403

    # 4. Invalid CSRF token MUST be rejected (403)
    invalid = client.patch(
        reverse("job-seeker-profile-me"),
        {"headline": "Bad CSRF"},
        format="json",
        HTTP_X_CSRFTOKEN="invalid-token-value",
    )
    assert invalid.status_code == 403

    # 5. Valid CSRF token succeeds
    ok = client.patch(
        reverse("job-seeker-profile-me"),
        {"headline": "Valid CSRF"},
        format="json",
        HTTP_X_CSRFTOKEN=new_csrf_token,
    )
    assert ok.status_code == 200
    assert ok.json()["headline"] == "Valid CSRF"


@pytest.mark.django_db
def test_session_rotation_and_password_reset_revokes_sessions() -> None:
    user = User.objects.create_user(
        email="reset@example.com",
        password=STRONG_PASSWORD,
        full_name="Reset User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    client = APIClient()
    client.get(reverse("auth-csrf"))
    old_session_key = client.session.session_key

    login_res = client.post(
        reverse("auth-login"),
        {"email": "reset@example.com", "password": STRONG_PASSWORD},
        format="json",
    )
    assert login_res.status_code == 200
    assert client.session.session_key != old_session_key

    # Account enumeration protection: unknown email returns identical 200 response
    unknown_res = client.post(
        reverse("auth-password-reset"),
        {"email": "doesnotexist@example.com"},
        format="json",
    )
    known_res = client.post(
        reverse("auth-password-reset"),
        {"email": "reset@example.com"},
        format="json",
    )
    assert unknown_res.status_code == 200
    assert known_res.status_code == 200
    assert unknown_res.json() == known_res.json()
    assert len(mail.outbox) == 1

    reset_token = _extract_token_from_email(mail.outbox[0].body)

    # Confirm password reset
    confirm_res = client.post(
        reverse("auth-password-reset-confirm"),
        {
            "token": reset_token,
            "new_password": NEW_PASSWORD,
            "new_password_confirm": NEW_PASSWORD,
        },
        format="json",
    )
    assert confirm_res.status_code == 200

    # Existing session must be revoked after password reset
    assert client.get(reverse("auth-me")).status_code == 403

    # Token reuse must fail
    reuse_res = client.post(
        reverse("auth-password-reset-confirm"),
        {
            "token": reset_token,
            "new_password": NEW_PASSWORD,
            "new_password_confirm": NEW_PASSWORD,
        },
        format="json",
    )
    assert reuse_res.status_code == 400

    # Expired token must fail
    ActionToken.objects.create(
        user=user,
        purpose=TokenPurpose.PASSWORD_RESET,
        token_hash="0" * 64,
        expires_at=timezone.now() - timedelta(minutes=5),
    )
    assert (
        client.post(
            reverse("auth-password-reset-confirm"),
            {
                "token": "nonexistent-expired-token-123456",
                "new_password": NEW_PASSWORD,
                "new_password_confirm": NEW_PASSWORD,
            },
            format="json",
        ).status_code
        == 400
    )


@pytest.mark.django_db
def test_deactivated_account_blocked_and_login_rate_limiting() -> None:
    User.objects.create_user(
        email="suspended@example.com",
        password=STRONG_PASSWORD,
        full_name="Suspended User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.SUSPENDED,
    )
    client = APIClient()

    # Suspended user gets generic 401 (no account enumeration)
    res_suspended = client.post(
        reverse("auth-login"),
        {"email": "suspended@example.com", "password": STRONG_PASSWORD},
        format="json",
    )
    res_unknown = client.post(
        reverse("auth-login"),
        {"email": "unknown@example.com", "password": STRONG_PASSWORD},
        format="json",
    )
    assert res_suspended.status_code == 401
    assert res_unknown.status_code == 401
    assert res_suspended.json() == res_unknown.json()

    # Trigger rate limit (default 10/min; we already sent 2)
    statuses = []
    for _ in range(10):
        r = client.post(
            reverse("auth-login"),
            {"email": "unknown@example.com", "password": "wrong-password-123"},
            format="json",
        )
        statuses.append(r.status_code)
    assert 429 in statuses


@pytest.mark.django_db
def test_email_verification_enforcement_end_to_end(django_capture_on_commit_callbacks) -> None:
    client = APIClient()

    with django_capture_on_commit_callbacks(execute=True):
        reg = client.post(
            reverse("auth-register-job-seeker"),
            {
                "full_name": "Unverified Seeker",
                "email": "unverified.seeker@example.com",
                "password": STRONG_PASSWORD,
                "password_confirm": STRONG_PASSWORD,
                "accept_terms": True,
            },
            format="json",
        )
    assert reg.status_code == 201
    assert len(mail.outbox) == 1

    # Unverified user can log in and read /auth/me/ and profile GET
    assert (
        client.post(
            reverse("auth-login"),
            {"email": "unverified.seeker@example.com", "password": STRONG_PASSWORD},
            format="json",
        ).status_code
        == 200
    )
    assert client.get(reverse("auth-me")).status_code == 200
    assert client.get(reverse("job-seeker-profile-me")).status_code == 200

    # Protected profile write MUST be rejected while unverified
    blocked_patch = client.patch(
        reverse("job-seeker-profile-me"),
        {"headline": "Should Be Blocked"},
        format="json",
    )
    assert blocked_patch.status_code == 403

    # Verification resend remains accessible
    resend = client.post(
        reverse("auth-email-verification-resend"),
        {"email": "unverified.seeker@example.com"},
        format="json",
    )
    assert resend.status_code == 200
    assert len(mail.outbox) == 2

    # Verify with latest token -> writes now succeed, while RBAC still blocks employer endpoints
    latest_token = _extract_token_from_email(mail.outbox[-1].body)
    assert client.post(reverse("auth-email-verification"), {"token": latest_token}, format="json").status_code == 200

    allowed_patch = client.patch(
        reverse("job-seeker-profile-me"),
        {"headline": "Verified Engineer"},
        format="json",
    )
    assert allowed_patch.status_code == 200
    assert allowed_patch.json()["headline"] == "Verified Engineer"
    assert client.get(reverse("employer-profile-me")).status_code == 403


@pytest.mark.django_db
def test_password_change_session_revocation_and_csrf() -> None:
    User.objects.create_user(
        email="pwchange@example.com",
        password=STRONG_PASSWORD,
        full_name="Password Changer",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )

    client_1 = APIClient(enforce_csrf_checks=True)
    client_2 = APIClient()

    # Log in on two separate sessions
    csrf_1 = client_1.get(reverse("auth-csrf")).json()["csrfToken"]
    assert (
        client_1.post(
            reverse("auth-login"),
            {"email": "pwchange@example.com", "password": STRONG_PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_1,
        ).status_code
        == 200
    )
    csrf_after_login = client_1.get(reverse("auth-csrf")).json()["csrfToken"]

    assert (
        client_2.post(
            reverse("auth-login"),
            {"email": "pwchange@example.com", "password": STRONG_PASSWORD},
            format="json",
        ).status_code
        == 200
    )
    assert client_2.get(reverse("auth-me")).status_code == 200

    # Missing CSRF token rejected
    assert (
        client_1.post(
            reverse("auth-password-change"),
            {
                "current_password": STRONG_PASSWORD,
                "new_password": NEW_PASSWORD,
                "new_password_confirm": NEW_PASSWORD,
            },
            format="json",
        ).status_code
        == 403
    )

    # Wrong current password rejected
    assert (
        client_1.post(
            reverse("auth-password-change"),
            {
                "current_password": "WrongCurrentPassword123!",
                "new_password": NEW_PASSWORD,
                "new_password_confirm": NEW_PASSWORD,
            },
            format="json",
            HTTP_X_CSRFTOKEN=csrf_after_login,
        ).status_code
        == 400
    )

    # Valid password change succeeds, keeps client_1 alive, and revokes client_2
    ok = client_1.post(
        reverse("auth-password-change"),
        {
            "current_password": STRONG_PASSWORD,
            "new_password": NEW_PASSWORD,
            "new_password_confirm": NEW_PASSWORD,
        },
        format="json",
        HTTP_X_CSRFTOKEN=csrf_after_login,
    )
    assert ok.status_code == 200
    assert client_1.get(reverse("auth-me")).status_code == 200
    assert client_2.get(reverse("auth-me")).status_code == 403


@pytest.mark.django_db
def test_revoked_and_recruiter_employer_memberships() -> None:
    org = EmployerOrganization.objects.create(
        name="Everest Labs",
        slug="everest-labs",
        contact_email="hr@everestlabs.com.np",
    )
    recruiter = User.objects.create_user(
        email="recruiter@everestlabs.com.np",
        password=STRONG_PASSWORD,
        full_name="Recruiter Member",
        role=UserRole.EMPLOYER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    membership = EmployerMembership.objects.create(
        user=recruiter,
        organization=org,
        role=MembershipRole.RECRUITER,
        is_active=True,
    )

    client = APIClient()
    assert (
        client.post(
            reverse("auth-login"),
            {"email": "recruiter@everestlabs.com.np", "password": STRONG_PASSWORD},
            format="json",
        ).status_code
        == 200
    )

    # Recruiter can read own organization, but cannot modify it
    assert client.get(reverse("employer-profile-me")).status_code == 200
    assert client.get(reverse("employer-org-detail", args=[org.id])).status_code == 200
    assert client.patch(reverse("employer-profile-me"), {"industry": "Blocked"}, format="json").status_code == 403
    assert (
        client.patch(reverse("employer-org-detail", args=[org.id]), {"industry": "Blocked"}, format="json").status_code
        == 403
    )

    # Revoking membership immediately blocks both endpoints
    membership.is_active = False
    membership.save(update_fields=["is_active", "updated_at"])
    assert client.get(reverse("employer-profile-me")).status_code == 404
    assert client.get(reverse("employer-org-detail", args=[org.id])).status_code == 403

    # Re-activating restores authorized read access
    membership.is_active = True
    membership.save(update_fields=["is_active", "updated_at"])
    assert client.get(reverse("employer-profile-me")).status_code == 200
    assert client.get(reverse("employer-org-detail", args=[org.id])).status_code == 200


@pytest.mark.django_db
def test_expired_action_tokens_with_real_hashes() -> None:
    user = User.objects.create_user(
        email="expired@example.com",
        password=STRONG_PASSWORD,
        full_name="Expired Token User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.UNVERIFIED,
    )
    client = APIClient()

    # Real expired email verification token
    raw_verify_token = create_action_token(user, TokenPurpose.EMAIL_VERIFICATION, ttl_minutes=60)
    ActionToken.objects.filter(token_hash=hash_token(raw_verify_token)).update(
        expires_at=timezone.now() - timedelta(minutes=5)
    )
    verify_res = client.post(reverse("auth-email-verification"), {"token": raw_verify_token}, format="json")
    assert verify_res.status_code == 400

    # Real expired password reset token
    raw_reset_token = create_action_token(user, TokenPurpose.PASSWORD_RESET, ttl_minutes=30)
    ActionToken.objects.filter(token_hash=hash_token(raw_reset_token)).update(
        expires_at=timezone.now() - timedelta(minutes=5)
    )
    reset_res = client.post(
        reverse("auth-password-reset-confirm"),
        {
            "token": raw_reset_token,
            "new_password": NEW_PASSWORD,
            "new_password_confirm": NEW_PASSWORD,
        },
        format="json",
    )
    assert reset_res.status_code == 400


@pytest.mark.django_db
def test_redis_distributed_throttling_authenticated_and_shared_cache() -> None:
    # Verify Django default cache is Redis-backed and shared with independent Redis client
    default_cache = caches["default"]
    assert "RedisCache" in default_cache.__class__.__name__
    default_cache.set("phase32_probe", "shared-ok", timeout=30)
    direct_redis = redis.from_url(settings.REDIS_URL)
    matching_keys = direct_redis.keys("*phase32_probe*")
    assert len(matching_keys) >= 1

    # Verify authenticated user CANNOT bypass AuthScopeRateThrottle (5/hour on resend)
    user = User.objects.create_user(
        email="auth.throttle@example.com",
        password=STRONG_PASSWORD,
        full_name="Throttle User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.UNVERIFIED,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    statuses = [
        client.post(
            reverse("auth-email-verification-resend"),
            {"email": "auth.throttle@example.com"},
            format="json",
        ).status_code
        for _ in range(7)
    ]
    assert 200 in statuses
    assert 429 in statuses


# =============================================================================
# Phase 6.7.3.7.1: Verified Alternate-Email Recovery Foundation Tests
# =============================================================================


@pytest.mark.django_db(transaction=True)
def test_email_recovery_request_validation_suppression_antienum_and_rate_limits() -> None:
    """Verify password auth, normalization, suppression, FD-6 anti-enumeration, and 3/hour limit."""
    from datetime import timedelta
    from unittest.mock import patch

    from django.utils import timezone

    from apps.accounts.email_recovery import (
        EmailRecoveryAuthError,
        EmailRecoveryRateLimitError,
        EmailRecoveryValidationError,
        request_alternate_email_change,
    )
    from apps.accounts.models import (
        EmailChangeAudit,
        EmailChangeAuditEventType,
        EmailChangeRequest,
        EmailChangeRequestStatus,
    )
    from apps.notifications.models import SuppressionReason
    from apps.notifications.suppression import record_permanent_suppression, record_soft_bounce

    user = User.objects.create_user(
        email="suppressed-user@example.com",
        password=STRONG_PASSWORD,
        full_name="Recovery User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    other_user = User.objects.create_user(
        email="already-owned@example.com",
        password=STRONG_PASSWORD,
        full_name="Other User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    record_permanent_suppression(email=user.email, reason=SuppressionReason.HARD_BOUNCE, user=user)
    record_permanent_suppression(email="perm-supp-target@example.com", reason=SuppressionReason.SPAM_COMPLAINT)
    now = timezone.now()
    for i in range(3):
        record_soft_bounce(
            email="temp-supp-target@example.com",
            occurred_at=now - timedelta(days=i + 1),
            provider_event_key=f"rec-sb-{i}",
        )

    # 1. Wrong password rejected
    with pytest.raises(EmailRecoveryAuthError):
        request_alternate_email_change(
            user=user,
            target_email="valid-new@example.com",
            current_password="WrongPassword!999",
        )

    # 2. Invalid email & same-as-current rejected
    with pytest.raises(EmailRecoveryValidationError):
        request_alternate_email_change(
            user=user, target_email="not-an-email", current_password=STRONG_PASSWORD
        )
    with pytest.raises(EmailRecoveryValidationError):
        request_alternate_email_change(
            user=user,
            target_email="  SUPPRESSED-USER@EXAMPLE.COM ",
            current_password=STRONG_PASSWORD,
        )

    # 3. Permanently & temporarily suppressed target addresses rejected (and audited!)
    with pytest.raises(EmailRecoveryValidationError):
        request_alternate_email_change(
            user=user,
            target_email="perm-supp-target@example.com",
            current_password=STRONG_PASSWORD,
        )
    with pytest.raises(EmailRecoveryValidationError):
        request_alternate_email_change(
            user=user,
            target_email="temp-supp-target@example.com",
            current_password=STRONG_PASSWORD,
        )
    assert (
        EmailChangeAudit.objects.filter(
            user=user, event_type=EmailChangeAuditEventType.REJECTED_SUPPRESSED
        ).count()
        == 2
    )

    # 4. Already-owned email returns generic accepted=True, verification_dispatched=False (FD-6)
    with patch("apps.accounts.email_recovery.send_email_change_verification_email") as mock_send:
        taken_res = request_alternate_email_change(
            user=user,
            target_email=other_user.email,
            current_password=STRONG_PASSWORD,
        )
    assert taken_res.accepted is True
    assert taken_res.verification_dispatched is False
    assert taken_res.request_id is None
    mock_send.assert_not_called()
    assert (
        EmailChangeAudit.objects.filter(
            user=user, event_type=EmailChangeAuditEventType.REJECTED_TAKEN
        ).count()
        == 1
    )

    # 5. Rolling 3/hour rate limit now reached (2 REJECTED_SUPPRESSED + 1 REJECTED_TAKEN = 3!)
    with pytest.raises(EmailRecoveryRateLimitError):
        request_alternate_email_change(
            user=user,
            target_email="fresh-eligible@example.com",
            current_password=STRONG_PASSWORD,
        )

    # 6. Fresh user: valid request normalizes uppercase/whitespace, dispatches post-commit, supersedes prior
    user2 = User.objects.create_user(
        email="fresh-rec@example.com",
        password=STRONG_PASSWORD,
        full_name="Fresh User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    dispatched: list[dict] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: dispatched.append(kw),
    ):
        r1 = request_alternate_email_change(
            user=user2,
            target_email="  New.Alt1@Example.COM ",
            current_password=STRONG_PASSWORD,
        )
        r2 = request_alternate_email_change(
            user=user2,
            target_email="new.alt2@example.com",
            current_password=STRONG_PASSWORD,
        )
    assert r1.accepted is True and r1.verification_dispatched is True
    assert r2.accepted is True and r2.verification_dispatched is True
    assert len(dispatched) == 2
    assert dispatched[0]["recipient_email"] == "new.alt1@example.com"
    assert dispatched[1]["recipient_email"] == "new.alt2@example.com"
    # Prior pending request was superseded to CANCELLED; only 1 PENDING exists
    req1 = EmailChangeRequest.objects.get(pk=r1.request_id)
    req2 = EmailChangeRequest.objects.get(pk=r2.request_id)
    assert req1.status == EmailChangeRequestStatus.CANCELLED
    assert req2.status == EmailChangeRequestStatus.PENDING
    assert req2.target_email == "new.alt2@example.com"
    # Raw token is never stored on EmailChangeRequest
    assert req2.token_hash != dispatched[1]["raw_token"]
    assert len(req2.token_hash) == 64


@pytest.mark.django_db(transaction=True)
def test_email_recovery_confirmation_suppression_preservation_and_cooldown() -> None:
    """Verify atomic confirmation, login swap, permanent suppression retention, cooldown, and token guards."""
    from datetime import timedelta
    from unittest.mock import patch

    from django.contrib.auth import authenticate
    from django.core.exceptions import ValidationError
    from django.utils import timezone

    from apps.accounts.email_recovery import (
        EmailRecoveryRateLimitError,
        EmailRecoveryTokenError,
        confirm_alternate_email_change,
        request_alternate_email_change,
    )
    from apps.accounts.models import (
        EmailChangeAudit,
        EmailChangeAuditEventType,
        EmailChangeRequest,
        EmailChangeRequestStatus,
    )
    from apps.notifications.models import EmailSuppression, SuppressionReason
    from apps.notifications.suppression import get_active_suppression, record_permanent_suppression

    old_email = "perm-bounced@example.com"
    new_email = "recovered-verified@example.com"
    user = User.objects.create_user(
        email=old_email,
        password=STRONG_PASSWORD,
        full_name="Bounced User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    other_user = User.objects.create_user(
        email="cross-user@example.com",
        password=STRONG_PASSWORD,
        full_name="Cross User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    supp = record_permanent_suppression(
        email=old_email, reason=SuppressionReason.HARD_BOUNCE, user=user
    )

    captured_tokens: list[str] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: captured_tokens.append(kw["raw_token"]),
    ):
        req_res = request_alternate_email_change(
            user=user,
            target_email=new_email,
            current_password=STRONG_PASSWORD,
        )
    raw_token = captured_tokens[0]

    # Invalid & cross-user tokens rejected
    with pytest.raises(EmailRecoveryTokenError):
        confirm_alternate_email_change(user=user, raw_token="invalid-token")
    with pytest.raises(EmailRecoveryTokenError):
        confirm_alternate_email_change(user=other_user, raw_token=raw_token)

    # Confirm with valid token: previous email is suppressed so security notice MUST NOT be sent!
    with patch("apps.accounts.email_recovery.send_email_change_security_notification") as mock_sec:
        conf_res = confirm_alternate_email_change(user=user, raw_token=raw_token)
    mock_sec.assert_not_called()
    assert conf_res.previous_was_suppressed is True

    # Primary login identity swapped immediately (FD-1)
    user.refresh_from_db()
    assert user.email == new_email
    assert user.is_email_verified is True
    assert user.email_verified_at is not None
    assert authenticate(email=old_email, password=STRONG_PASSWORD) is None
    assert authenticate(email=new_email, password=STRONG_PASSWORD) == user

    # Previous suppression remains PERMANENTLY ACTIVE and unchanged!
    supp.refresh_from_db()
    assert supp.is_active is True
    assert supp.reason == SuppressionReason.HARD_BOUNCE
    assert get_active_suppression(old_email) is not None
    assert get_active_suppression(new_email) is None

    # Replay of same token rejected
    with pytest.raises(EmailRecoveryTokenError):
        confirm_alternate_email_change(user=user, raw_token=raw_token)

    # 24-hour post-change cooldown enforced (FD-4)
    with pytest.raises(EmailRecoveryRateLimitError):
        request_alternate_email_change(
            user=user,
            target_email="another-new@example.com",
            current_password=STRONG_PASSWORD,
        )

    # Audit records contain CONFIRMED & SECURITY_NOTIFICATION_SUPPRESSED, zero raw tokens/emails, and are append-only
    audits = list(EmailChangeAudit.objects.filter(user=user))
    event_types = {a.event_type for a in audits}
    assert EmailChangeAuditEventType.CONFIRMED in event_types
    assert EmailChangeAuditEventType.SECURITY_NOTIFICATION_SUPPRESSED in event_types
    for a in audits:
        assert raw_token not in a.detail
        assert old_email not in a.previous_email_masked
        assert new_email not in a.target_email_masked
    with pytest.raises(ValidationError):
        audits[0].detail = "tampered"
        audits[0].save()
    with pytest.raises(ValidationError):
        audits[0].delete()

    # Additional confirmation edge cases: expired, suppressed between req & confirm, claimed between req & confirm
    u_edge = User.objects.create_user(
        email="edge-rec@example.com",
        password=STRONG_PASSWORD,
        full_name="Edge User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    edge_tokens: list[str] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: edge_tokens.append(kw["raw_token"]),
    ):
        r_exp = request_alternate_email_change(
            user=u_edge, target_email="edge-target1@example.com", current_password=STRONG_PASSWORD
        )
    EmailChangeRequest.objects.filter(pk=r_exp.request_id).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    with pytest.raises(EmailRecoveryTokenError):
        confirm_alternate_email_change(user=u_edge, raw_token=edge_tokens[-1])

    # Target suppressed between request and confirmation
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: edge_tokens.append(kw["raw_token"]),
    ):
        request_alternate_email_change(
            user=u_edge, target_email="edge-target2@example.com", current_password=STRONG_PASSWORD
        )
    record_permanent_suppression(email="edge-target2@example.com", reason=SuppressionReason.HARD_BOUNCE)
    with pytest.raises(EmailRecoveryTokenError):
        confirm_alternate_email_change(user=u_edge, raw_token=edge_tokens[-1])

    # Target claimed by another account between request and confirmation
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: edge_tokens.append(kw["raw_token"]),
    ):
        request_alternate_email_change(
            user=u_edge, target_email="edge-target3@example.com", current_password=STRONG_PASSWORD
        )
    User.objects.create_user(
        email="edge-target3@example.com",
        password=STRONG_PASSWORD,
        full_name="Squatter",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
    )
    with pytest.raises(EmailRecoveryTokenError):
        confirm_alternate_email_change(user=u_edge, raw_token=edge_tokens[-1])


@pytest.mark.django_db(transaction=True)
def test_email_recovery_security_notice_sent_when_previous_not_suppressed() -> None:
    """FD-5: Non-suppressed previous address receives security notice without revealing new email."""
    from unittest.mock import patch

    from apps.accounts.email_recovery import (
        confirm_alternate_email_change,
        request_alternate_email_change,
    )
    from apps.accounts.models import EmailChangeAudit, EmailChangeAuditEventType
    from apps.notifications.services import EmailSendResult

    old_email = "unsuppressed-old@example.com"
    new_email = "unsuppressed-new@example.com"
    user = User.objects.create_user(
        email=old_email,
        password=STRONG_PASSWORD,
        full_name="Normal User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )

    tokens: list[str] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: tokens.append(kw["raw_token"]),
    ):
        request_alternate_email_change(
            user=user, target_email=new_email, current_password=STRONG_PASSWORD
        )

    sent_payloads: list[dict] = []
    with patch(
        "apps.notifications.services.send_transactional_email",
        side_effect=lambda **kw: (sent_payloads.append(kw), EmailSendResult("sec-1", "brevo"))[1],
    ):
        confirm_alternate_email_change(user=user, raw_token=tokens[0])

    assert len(sent_payloads) == 1
    assert sent_payloads[0]["recipient_email"] == old_email
    assert new_email not in sent_payloads[0]["text_content"]
    assert new_email not in sent_payloads[0]["html_content"]
    assert EmailChangeAudit.objects.filter(
        user=user, event_type=EmailChangeAuditEventType.SECURITY_NOTIFICATION_SENT
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_email_recovery_concurrent_postgresql_confirmation_and_claim_races() -> None:
    """Real PostgreSQL barrier tests: concurrent confirmations, concurrent requests, and target-email race."""
    import threading
    from unittest.mock import patch

    from django.db import connections

    from apps.accounts.email_recovery import (
        EmailRecoveryTokenError,
        confirm_alternate_email_change,
        request_alternate_email_change,
    )
    from apps.accounts.models import EmailChangeRequest, EmailChangeRequestStatus

    # A. 3 concurrent confirmations of the same token -> exactly 1 succeeds
    u1 = User.objects.create_user(
        email="conc-conf-1@example.com",
        password=STRONG_PASSWORD,
        full_name="Conc Conf",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    tokens: list[str] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: tokens.append(kw["raw_token"]),
    ):
        request_alternate_email_change(
            user=u1, target_email="conc-conf-new@example.com", current_password=STRONG_PASSWORD
        )

    barrier = threading.Barrier(3)
    successes: list[str] = []
    token_errors: list[Exception] = []
    unexpected: list[Exception] = []

    def confirm_worker() -> None:
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            with patch("apps.accounts.email_recovery.send_email_change_security_notification"):
                res = confirm_alternate_email_change(user=u1, raw_token=tokens[0])
            successes.append(res.user.email)
        except EmailRecoveryTokenError as exc:
            token_errors.append(exc)
        except Exception as exc:
            unexpected.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=confirm_worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert not unexpected
    assert len(successes) == 1
    assert len(token_errors) == 2

    # B. 2 different users concurrently confirming the SAME target email -> exactly 1 wins
    ua = User.objects.create_user(
        email="race-a@example.com",
        password=STRONG_PASSWORD,
        full_name="Race A",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    ub = User.objects.create_user(
        email="race-b@example.com",
        password=STRONG_PASSWORD,
        full_name="Race B",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    shared_target = "contested-target@example.com"
    tok_a: list[str] = []
    tok_b: list[str] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: tok_a.append(kw["raw_token"]),
    ):
        request_alternate_email_change(user=ua, target_email=shared_target, current_password=STRONG_PASSWORD)
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: tok_b.append(kw["raw_token"]),
    ):
        request_alternate_email_change(user=ub, target_email=shared_target, current_password=STRONG_PASSWORD)

    b2 = threading.Barrier(2)
    race_wins: list[str] = []
    race_errs: list[Exception] = []
    race_unexp: list[Exception] = []

    def claim_target(u: User, tok: str) -> None:
        connections.close_all()
        try:
            b2.wait(timeout=5)
            with patch("apps.accounts.email_recovery.send_email_change_security_notification"):
                res = confirm_alternate_email_change(user=u, raw_token=tok)
            race_wins.append(str(res.user.pk))
        except EmailRecoveryTokenError as exc:
            race_errs.append(exc)
        except Exception as exc:
            race_unexp.append(exc)
        finally:
            connections.close_all()

    ta = threading.Thread(target=claim_target, args=(ua, tok_a[0]))
    tb = threading.Thread(target=claim_target, args=(ub, tok_b[0]))
    ta.start()
    tb.start()
    ta.join(timeout=10)
    tb.join(timeout=10)

    assert not race_unexp
    assert len(race_wins) == 1
    assert len(race_errs) == 1
    assert User.objects.filter(email=shared_target).count() == 1

    # C. 3 concurrent requests for the same account -> serialized cleanly, at most 1 PENDING row
    uc = User.objects.create_user(
        email="conc-req@example.com",
        password=STRONG_PASSWORD,
        full_name="Conc Req",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    b3 = threading.Barrier(3)
    req_unexp: list[Exception] = []

    def req_worker(i: int) -> None:
        connections.close_all()
        try:
            b3.wait(timeout=5)
            with patch("apps.accounts.email_recovery.send_email_change_verification_email"):
                request_alternate_email_change(
                    user=uc,
                    target_email=f"conc-req-alt-{i}@example.com",
                    current_password=STRONG_PASSWORD,
                )
        except Exception as exc:
            req_unexp.append(exc)
        finally:
            connections.close_all()

    t_reqs = [threading.Thread(target=req_worker, args=(i,)) for i in range(3)]
    for t in t_reqs:
        t.start()
    for t in t_reqs:
        t.join(timeout=10)

    assert not req_unexp
    assert (
        EmailChangeRequest.objects.filter(
            user=uc, status=EmailChangeRequestStatus.PENDING
        ).count()
        == 1
    )


@pytest.mark.django_db(transaction=True)
def test_email_recovery_outbox_pending_event_resolves_new_primary_email() -> None:
    """Pending outbox events dispatched after email recovery deliver to the new verified email."""
    from unittest.mock import patch

    from apps.accounts.email_recovery import (
        confirm_alternate_email_change,
        request_alternate_email_change,
    )
    from apps.applications.services import submit_application
    from apps.notifications.models import SuppressionReason
    from apps.notifications.outbox import drain_application_outbox
    from apps.notifications.services import EmailSendResult
    from apps.notifications.suppression import get_active_suppression, record_permanent_suppression
    from apps.notifications.tests import _build_marketplace_fixture

    fx = _build_marketplace_fixture("rec-outbox")
    candidate = fx["candidate"]
    old_email = candidate.email
    new_email = "recovered-candidate-outbox@example.com"
    candidate.set_password(STRONG_PASSWORD)
    candidate.save(update_fields=["password"])

    # Permanently suppress old_email, then submit application (queues PENDING outbox event)
    record_permanent_suppression(email=old_email, reason=SuppressionReason.HARD_BOUNCE, user=candidate)
    submit_application(
        candidate_user=candidate,
        job=fx["job"],
        document=None,
        cv_consent_accepted=False,
    )

    # Candidate recovers primary email before outbox drains
    tokens: list[str] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: tokens.append(kw["raw_token"]),
    ):
        request_alternate_email_change(
            user=candidate, target_email=new_email, current_password=STRONG_PASSWORD
        )
    confirm_alternate_email_change(user=candidate, raw_token=tokens[0])

    # Now drain outbox: candidate receipt goes to new_email, NEVER old_email!
    sent_to: list[str] = []
    with patch(
        "apps.notifications.outbox.send_transactional_email",
        side_effect=lambda **kw: (sent_to.append(kw["recipient_email"]), EmailSendResult("ok-rec", "brevo"))[1],
    ):
        drain_application_outbox(batch_size=10)

    assert new_email in sent_to
    assert old_email not in sent_to
    assert get_active_suppression(old_email) is not None


# =============================================================================
# Phase 6.7.3.7.2: Recovery & Delivery-Status API Endpoint Tests
# =============================================================================


@pytest.mark.django_db(transaction=True)
def test_email_recovery_api_csrf_status_antienum_session_rotation_and_cooldown(settings) -> None:
    """Verify /me/ delivery status, CSRF enforcement, FD-6 generic 202, confirm rotation, and 429 cooldown."""
    from unittest.mock import patch

    from django.core.cache import cache

    from apps.notifications.models import SuppressionReason
    from apps.notifications.suppression import get_active_suppression, record_permanent_suppression

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()

    old_email = "api-suppressed@example.com"
    new_email = "api-recovered@example.com"
    user = User.objects.create_user(
        email=old_email,
        password=STRONG_PASSWORD,
        full_name="API Recovery User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    other_user = User.objects.create_user(
        email="api-other@example.com",
        password=STRONG_PASSWORD,
        full_name="API Other",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )

    # 1. Anonymous rejected (403)
    anon = APIClient()
    assert (
        anon.post(
            reverse("auth-email-change-request"),
            {"new_email": new_email, "current_password": STRONG_PASSWORD},
            format="json",
        ).status_code
        == 403
    )
    assert (
        anon.post(
            reverse("auth-email-change-confirm"),
            {"token": "x" * 32},
            format="json",
        ).status_code
        == 403
    )

    # 2. Real session login + CSRF enforcement
    client = APIClient(enforce_csrf_checks=True)
    csrf_res = client.get(reverse("auth-csrf"))
    csrf_token = csrf_res.json()["csrfToken"]
    login_res = client.post(
        reverse("auth-login"),
        {"email": old_email, "password": STRONG_PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert login_res.status_code == 200
    assert login_res.json()["user"]["email_delivery_status"]["status"] == "ACTIVE"
    assert login_res.json()["user"]["email_delivery_status"]["recovery_required"] is False

    # Refresh CSRF token after login rotation
    csrf_token = client.get(reverse("auth-csrf")).json()["csrfToken"]

    # Activate permanent suppression -> /me/ reports PERMANENTLY_SUPPRESSED without internal reason
    record_permanent_suppression(email=old_email, reason=SuppressionReason.SPAM_COMPLAINT, user=user)
    me_res = client.get(reverse("auth-me"))
    assert me_res.status_code == 200
    eds = me_res.json()["email_delivery_status"]
    assert eds == {
        "status": "PERMANENTLY_SUPPRESSED",
        "recovery_required": True,
    }
    assert "pending_alternate_email_masked" not in eds
    assert "pending_expires_at" not in eds
    assert "SPAM" not in str(eds)

    # Missing CSRF token rejected (403)
    assert (
        client.post(
            reverse("auth-email-change-request"),
            {"new_email": new_email, "current_password": STRONG_PASSWORD},
            format="json",
        ).status_code
        == 403
    )

    # Unknown field rejected (400)
    assert (
        client.post(
            reverse("auth-email-change-request"),
            {"new_email": new_email, "current_password": STRONG_PASSWORD, "user": str(other_user.pk)},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        ).status_code
        == 400
    )

    # Wrong password rejected (400)
    assert (
        client.post(
            reverse("auth-email-change-request"),
            {"new_email": new_email, "current_password": "WrongPassword!999"},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        ).status_code
        == 400
    )

    # Already-owned target email returns identical generic 202 (FD-6)
    with patch("apps.accounts.email_recovery.send_email_change_verification_email") as mock_send:
        taken_res = client.post(
            reverse("auth-email-change-request"),
            {"new_email": other_user.email, "current_password": STRONG_PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
    assert taken_res.status_code == 202
    mock_send.assert_not_called()

    # Eligible target email returns identical 202 and dispatches token
    tokens: list[str] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: tokens.append(kw["raw_token"]),
    ):
        ok_req = client.post(
            reverse("auth-email-change-request"),
            {"new_email": new_email, "current_password": STRONG_PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
    assert ok_req.status_code == 202
    assert ok_req.json() == taken_res.json()
    assert len(tokens) == 1

    # /me/ must NOT expose pending recovery metadata (prevents FD-6 enumeration side-channel)
    me_after_eligible = client.get(reverse("auth-me")).json()["email_delivery_status"]
    assert me_after_eligible == {
        "status": "PERMANENTLY_SUPPRESSED",
        "recovery_required": True,
    }
    assert "pending_alternate_email_masked" not in me_after_eligible
    assert "pending_expires_at" not in me_after_eligible

    # Confirm via API: rotates session key, updates user.email, preserves old suppression
    old_session_key = client.cookies["sessionid"].value
    with patch("apps.accounts.email_recovery.send_email_change_security_notification") as mock_sec:
        conf_res = client.post(
            reverse("auth-email-change-confirm"),
            {"token": tokens[0]},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
    assert conf_res.status_code == 200
    mock_sec.assert_not_called()
    assert client.cookies["sessionid"].value != old_session_key
    assert conf_res.json()["user"]["email"] == new_email
    assert conf_res.json()["user"]["email_delivery_status"]["status"] == "ACTIVE"
    assert conf_res.json()["user"]["email_delivery_status"]["recovery_required"] is False
    assert get_active_suppression(old_email) is not None

    # Subsequent request within 24h cooldown returns 429
    cooldown_res = client.post(
        reverse("auth-email-change-request"),
        {"new_email": "third-email@example.com", "current_password": STRONG_PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert cooldown_res.status_code == 429


@pytest.mark.django_db(transaction=True)
def test_email_recovery_api_anti_enumeration_and_uniform_confirm_errors(settings) -> None:
    """FINDING-673712-01 & 02: /me/ reveals zero pending metadata; confirm errors are uniform."""
    from datetime import timedelta
    from unittest.mock import patch

    from django.core.cache import cache
    from django.utils import timezone

    from apps.accounts.models import EmailChangeRequest
    from apps.notifications.models import SuppressionReason
    from apps.notifications.suppression import record_permanent_suppression, record_soft_bounce

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()

    user = User.objects.create_user(
        email="antienum-probe@example.com",
        password=STRONG_PASSWORD,
        full_name="Probe User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )
    victim = User.objects.create_user(
        email="antienum-victim@example.com",
        password=STRONG_PASSWORD,
        full_name="Victim User",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
        is_email_verified=True,
    )

    client = APIClient(enforce_csrf_checks=True)
    csrf_token = client.get(reverse("auth-csrf")).json()["csrfToken"]
    assert (
        client.post(
            reverse("auth-login"),
            {"email": user.email, "password": STRONG_PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        ).status_code
        == 200
    )
    csrf_token = client.get(reverse("auth-csrf")).json()["csrfToken"]

    # 1. Verify all 3 delivery statuses expose ONLY {"status", "recovery_required"}
    assert client.get(reverse("auth-me")).json()["email_delivery_status"] == {
        "status": "ACTIVE",
        "recovery_required": False,
    }

    now = timezone.now()
    for i in range(3):
        record_soft_bounce(
            email=user.email,
            user=user,
            occurred_at=now - timedelta(days=i + 1),
            provider_event_key=f"antienum-sb-{i}",
        )
    assert client.get(reverse("auth-me")).json()["email_delivery_status"] == {
        "status": "TEMPORARILY_SUPPRESSED",
        "recovery_required": True,
    }

    record_permanent_suppression(email=user.email, reason=SuppressionReason.HARD_BOUNCE, user=user)
    assert client.get(reverse("auth-me")).json()["email_delivery_status"] == {
        "status": "PERMANENTLY_SUPPRESSED",
        "recovery_required": True,
    }

    # 2. Already-owned vs unregistered email: identical 202 AND identical /me/ response
    with patch("apps.accounts.email_recovery.send_email_change_verification_email") as mock_taken:
        res_taken = client.post(
            reverse("auth-email-change-request"),
            {"new_email": victim.email, "current_password": STRONG_PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
    mock_taken.assert_not_called()
    me_after_taken = client.get(reverse("auth-me")).json()["email_delivery_status"]

    tokens: list[str] = []
    with patch(
        "apps.accounts.email_recovery.send_email_change_verification_email",
        side_effect=lambda **kw: tokens.append(kw["raw_token"]),
    ):
        res_free = client.post(
            reverse("auth-email-change-request"),
            {"new_email": "antienum-free@example.com", "current_password": STRONG_PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
    me_after_free = client.get(reverse("auth-me")).json()["email_delivery_status"]

    assert res_taken.status_code == 202
    assert res_free.status_code == 202
    assert res_taken.json() == res_free.json()
    assert me_after_taken == me_after_free == {
        "status": "PERMANENTLY_SUPPRESSED",
        "recovery_required": True,
    }

    # 3. Uniform generic confirmation error across invalid, expired, stale, and target-claimed tokens
    expected_generic = "This verification link is invalid or has expired."

    # Invalid token
    r_inv = client.post(
        reverse("auth-email-change-confirm"),
        {"token": "invalid-token-value-123456"},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert r_inv.status_code == 400
    assert r_inv.json()["detail"] == expected_generic

    # Target claimed by another user between request and confirmation
    User.objects.create_user(
        email="antienum-free@example.com",
        password=STRONG_PASSWORD,
        full_name="Squatter",
        role=UserRole.JOB_SEEKER,
        account_status=AccountStatus.ACTIVE,
    )
    r_claimed = client.post(
        reverse("auth-email-change-confirm"),
        {"token": tokens[0]},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert r_claimed.status_code == 400
    assert r_claimed.json()["detail"] == expected_generic

    # Expired token
    req_obj = EmailChangeRequest.objects.get(user=user, target_email="antienum-free@example.com")
    User.objects.filter(email="antienum-free@example.com").delete()
    EmailChangeRequest.objects.filter(pk=req_obj.pk).update(expires_at=now - timedelta(minutes=1))
    r_exp = client.post(
        reverse("auth-email-change-confirm"),
        {"token": tokens[0]},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert r_exp.status_code == 400
    assert r_exp.json()["detail"] == expected_generic

    # Stale previous_email mismatch
    EmailChangeRequest.objects.filter(pk=req_obj.pk).update(
        expires_at=now + timedelta(minutes=20),
        previous_email="different-old@example.com",
    )
    r_stale = client.post(
        reverse("auth-email-change-confirm"),
        {"token": tokens[0]},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert r_stale.status_code == 400
    assert r_stale.json()["detail"] == expected_generic


@pytest.mark.django_db
def test_email_change_confirm_role_aware_redirect_path(settings) -> None:
    """Phase 7.1.3.2: EmailChangeConfirmView returns server-controlled redirect_path per role."""
    from datetime import timedelta
    from django.core.cache import cache
    from django.urls import reverse
    from django.utils import timezone
    from rest_framework.test import APIClient

    from apps.accounts.models import AccountStatus, EmailChangeRequest, EmailChangeRequestStatus, User, UserRole
    from apps.accounts.services import hash_token

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    now = timezone.now()

    cases = [
        (UserRole.JOB_SEEKER, False, "redir-seeker@example.com", "redir-seeker-new@example.com", "/seeker/settings"),
        (UserRole.EMPLOYER, False, "redir-emp@example.com", "redir-emp-new@example.com", "/employer/settings"),
        (UserRole.SUPERADMIN, True, "redir-admin@gantav.com", "redir-admin-new@gantav.com", "/"),
    ]

    for role, is_super, old_email, new_email, expected_redirect in cases:
        if is_super:
            user = User.objects.create_superuser(email=old_email, password="StrongPassword!123", full_name="Admin")
        else:
            user = User.objects.create_user(
                email=old_email,
                password="StrongPassword!123",
                full_name="Test User",
                role=role,
                account_status=AccountStatus.ACTIVE,
                is_email_verified=True,
                email_verified_at=now,
            )
        raw_token = f"synth-role-token-{role.lower()}-1234567890"
        EmailChangeRequest.objects.create(
            user=user,
            previous_email=old_email,
            target_email=new_email,
            token_hash=hash_token(raw_token),
            status=EmailChangeRequestStatus.PENDING,
            expires_at=now + timedelta(minutes=20),
        )
        client = APIClient()
        client.force_authenticate(user=user)

        # Unknown redirect_path field from client is rejected (strict allowlist)
        bad = client.post(
            reverse("auth-email-change-confirm"),
            {"token": raw_token, "redirect_path": "https://evil.example"},
            format="json",
        )
        assert bad.status_code == 400

        res = client.post(
            reverse("auth-email-change-confirm"),
            {"token": raw_token},
            format="json",
        )
        assert res.status_code == 200
        assert res.json()["redirect_path"] == expected_redirect
        assert res.json()["user"]["email"] == new_email
