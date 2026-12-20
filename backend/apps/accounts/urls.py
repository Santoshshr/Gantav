"""Authentication URL routes (/api/v1/auth/)."""
from django.urls import path

from .views import (
    CsrfBootstrapView,
    EmailChangeConfirmView,
    EmailChangeRequestView,
    EmailVerificationResendView,
    EmailVerificationView,
    EmployerRegisterView,
    JobSeekerRegisterView,
    LoginView,
    LogoutView,
    MeView,
    PasswordChangeView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    SuperAdminAccessCheckView,
)

urlpatterns = [
    path("csrf/", CsrfBootstrapView.as_view(), name="auth-csrf"),
    path("register/job-seeker/", JobSeekerRegisterView.as_view(), name="auth-register-job-seeker"),
    path("register/employer/", EmployerRegisterView.as_view(), name="auth-register-employer"),
    path("login/", LoginView.as_view(), name="auth-login"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("password-reset/", PasswordResetRequestView.as_view(), name="auth-password-reset"),
    path("password-reset/confirm/", PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("password-change/", PasswordChangeView.as_view(), name="auth-password-change"),
    path("email-verification/", EmailVerificationView.as_view(), name="auth-email-verification"),
    path("email-verification/resend/", EmailVerificationResendView.as_view(), name="auth-email-verification-resend"),
    path("email-change/request/", EmailChangeRequestView.as_view(), name="auth-email-change-request"),
    path("email-change/confirm/", EmailChangeConfirmView.as_view(), name="auth-email-change-confirm"),
    path("admin-check/", SuperAdminAccessCheckView.as_view(), name="auth-admin-check"),
]

