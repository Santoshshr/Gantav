"""Redis-backed throttling for public job search and employer job creation."""
from apps.accounts.throttling import AuthScopeRateThrottle


class PublicJobSearchThrottle(AuthScopeRateThrottle):
    scope = "public_jobs_search"


class EmployerJobCreateThrottle(AuthScopeRateThrottle):
    scope = "employer_job_create"

