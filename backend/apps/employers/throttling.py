"""Rate-limiting throttles for employer organization verification actions."""
from rest_framework.throttling import UserRateThrottle


class EmployerVerificationResubmitThrottle(UserRateThrottle):
    """Bound verification resubmission attempts per authenticated employer."""

    scope = "employer_verification_resubmit"
    rate = "5/hour"

