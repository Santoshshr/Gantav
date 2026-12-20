"""Rate-limiting throttles for employer organization verification actions."""
from rest_framework.throttling import UserRateThrottle


class EmployerVerificationResubmitThrottle(UserRateThrottle):
    """Bound verification resubmission attempts per authenticated employer."""

    scope = "employer_verification_resubmit"
    rate = "5/hour"




class EmployerInvitationCreateThrottle(UserRateThrottle):
    """Bound invitation creation rate per authenticated employer."""

    scope = "employer_invitation_create"
    rate = "20/hour"


class EmployerInvitationResendThrottle(UserRateThrottle):
    """Bound invitation resend rate per authenticated employer."""

    scope = "employer_invitation_resend"
    rate = "15/hour"


class EmployerInvitationAcceptThrottle(UserRateThrottle):
    """Bound invitation token acceptance attempts per authenticated user."""

    scope = "employer_invitation_accept"
    rate = "10/hour"
