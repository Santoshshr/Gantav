"""Distributed Redis-backed DRF throttle classes covering both anonymous and authenticated requests."""
from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView


class AuthScopeRateThrottle(SimpleRateThrottle):
    """Rate-limit both anonymous (by trusted client IP) and authenticated (by user PK) requests."""

    def get_cache_key(self, request: Request, view: APIView) -> str:
        if request.user and request.user.is_authenticated:
            ident = f"user:{request.user.pk}"
        else:
            ident = f"ip:{self.get_ident(request)}"
        return self.cache_format % {
            "scope": self.scope,
            "ident": ident,
        }


class LoginRateThrottle(AuthScopeRateThrottle):
    scope = "auth_login"


class RegisterRateThrottle(AuthScopeRateThrottle):
    scope = "auth_register"


class PasswordResetRateThrottle(AuthScopeRateThrottle):
    scope = "auth_password_reset"


class PasswordChangeRateThrottle(AuthScopeRateThrottle):
    scope = "auth_password_change"


class EmailVerificationThrottle(AuthScopeRateThrottle):
    scope = "auth_email_verify"


class EmailVerificationResendThrottle(AuthScopeRateThrottle):
    scope = "auth_email_resend"


class EmailChangeRequestThrottle(AuthScopeRateThrottle):
    scope = "auth_email_change_request"


class EmailChangeConfirmThrottle(AuthScopeRateThrottle):
    scope = "auth_email_change_confirm"
