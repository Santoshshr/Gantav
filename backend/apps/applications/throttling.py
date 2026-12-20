"""Redis-backed distributed throttling for candidate and employer application endpoints."""
import logging

from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.accounts.throttling import AuthScopeRateThrottle

logger = logging.getLogger(__name__)


class RateLimitBackendUnavailable(APIException):
    """Fail-closed 503 response when Redis/cache throttle storage is unreachable."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Rate-limiting service is temporarily unavailable. Please retry shortly."
    default_code = "rate_limit_backend_unavailable"


class _FailClosedEmployerThrottle(AuthScopeRateThrottle):
    """Fail closed with 503 (never fail open or unhandled 500) on cache/Redis outage."""

    def allow_request(self, request: Request, view: APIView) -> bool:
        try:
            return super().allow_request(request, view)
        except Exception as exc:
            logger.error(
                "Throttle cache backend error on scope '%s' (%s); failing closed with 503.",
                self.scope,
                exc.__class__.__name__,
            )
            raise RateLimitBackendUnavailable() from exc


class ApplicationSubmitThrottle(AuthScopeRateThrottle):
    scope = "application_submit"


class ApplicationActionThrottle(AuthScopeRateThrottle):
    scope = "application_action"


class EmployerCvDownloadThrottle(_FailClosedEmployerThrottle):
    scope = "employer_cv_download"


class EmployerRecruitmentActionThrottle(_FailClosedEmployerThrottle):
    scope = "employer_recruitment_action"

