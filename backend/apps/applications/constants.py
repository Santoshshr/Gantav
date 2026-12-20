"""Domain enums and policy constants for Candidate Applications & Hiring Pipeline."""
from django.db import models

DEFAULT_CV_CONSENT_VERSION = "v1.0"
RECOMMENDED_EMPLOYER_PRESIGNED_URL_TTL_SECONDS = 90  # Target 60-120s for Phase 6.4 signed URLs
MAX_EMPLOYER_PRESIGNED_URL_TTL_SECONDS = 120


class DocumentAccessResult(models.TextChoices):
    GRANTED = "GRANTED", "Granted"
    DENIED = "DENIED", "Denied"


class ApplicationStatus(models.TextChoices):
    SUBMITTED = "SUBMITTED", "Submitted"
    UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
    SHORTLISTED = "SHORTLISTED", "Shortlisted"
    INTERVIEW = "INTERVIEW", "Interview"
    OFFERED = "OFFERED", "Offered"
    HIRED = "HIRED", "Hired"
    REJECTED = "REJECTED", "Rejected"
    WITHDRAWN = "WITHDRAWN", "Withdrawn"


TERMINAL_APPLICATION_STATUSES = frozenset(
    {
        ApplicationStatus.HIRED,
        ApplicationStatus.REJECTED,
        ApplicationStatus.WITHDRAWN,
    }
)

# Applications in these statuses immediately lose employer CV download eligibility.
CV_INELIGIBLE_APPLICATION_STATUSES = frozenset(
    {
        ApplicationStatus.WITHDRAWN,
        ApplicationStatus.REJECTED,
    }
)

# Explicit job lifecycle allowlist permitting employer CV downloads for existing applicants.
# Excludes DRAFT, PENDING_REVIEW, REJECTED, and ARCHIVED.
CV_ELIGIBLE_JOB_STATUSES = frozenset(
    {
        "PUBLISHED",
        "PAUSED",
        "CLOSED",
        "EXPIRED",
    }
)


class OfferStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    ISSUED = "ISSUED", "Issued"
    ACCEPTED = "ACCEPTED", "Accepted"
    DECLINED = "DECLINED", "Declined"
    WITHDRAWN = "WITHDRAWN", "Withdrawn"
    EXPIRED = "EXPIRED", "Expired"


TERMINAL_OFFER_STATUSES = frozenset(
    {
        OfferStatus.ACCEPTED,
        OfferStatus.DECLINED,
        OfferStatus.WITHDRAWN,
        OfferStatus.EXPIRED,
    }
)


class ConsentEventType(models.TextChoices):
    GRANTED = "GRANTED", "Granted"
    REVOKED = "REVOKED", "Revoked"


class ConsentPurpose(models.TextChoices):
    JOB_APPLICATION_CV_REVIEW = "JOB_APPLICATION_CV_REVIEW", "Job Application CV Review"


class InterviewMode(models.TextChoices):
    ONSITE = "ONSITE", "On-site"
    VIDEO = "VIDEO", "Video Call"
    PHONE = "PHONE", "Phone"


class InterviewStatus(models.TextChoices):
    SCHEDULED = "SCHEDULED", "Scheduled"
    COMPLETED = "COMPLETED", "Completed"
    CANCELLED = "CANCELLED", "Cancelled"
    RESCHEDULED = "RESCHEDULED", "Rescheduled"
    NO_SHOW = "NO_SHOW", "No Show"


class InterviewOutcome(models.TextChoices):
    PENDING = "PENDING", "Pending"
    STRONG_YES = "STRONG_YES", "Strong Yes"
    YES = "YES", "Yes"
    NO = "NO", "No"
    UNDECIDED = "UNDECIDED", "Undecided"


class OutboxEventStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    PROCESSING = "PROCESSING", "Processing"
    SENT = "SENT", "Sent"
    FAILED = "FAILED", "Failed"
    DEAD_LETTER = "DEAD_LETTER", "Dead Letter"


class OutboxEventType(models.TextChoices):
    APPLICATION_SUBMITTED = "APPLICATION_SUBMITTED", "Application Submitted"
    APPLICATION_STATUS_CHANGED = "APPLICATION_STATUS_CHANGED", "Application Status Changed"
    APPLICATION_WITHDRAWN = "APPLICATION_WITHDRAWN", "Application Withdrawn"
    CV_CONSENT_GRANTED = "CV_CONSENT_GRANTED", "CV Consent Granted"
    CV_CONSENT_REVOKED = "CV_CONSENT_REVOKED", "CV Consent Revoked"
    INTERVIEW_SCHEDULED = "INTERVIEW_SCHEDULED", "Interview Scheduled"
    INTERVIEW_UPDATED = "INTERVIEW_UPDATED", "Interview Updated"
    OFFER_ISSUED = "OFFER_ISSUED", "Offer Issued"
    OFFER_ACCEPTED = "OFFER_ACCEPTED", "Offer Accepted"
    OFFER_DECLINED = "OFFER_DECLINED", "Offer Declined"
    OFFER_WITHDRAWN = "OFFER_WITHDRAWN", "Offer Withdrawn"
    ORGANIZATION_APPROVED = "ORGANIZATION_APPROVED", "Organization Approved"
    ORGANIZATION_REJECTED = "ORGANIZATION_REJECTED", "Organization Rejected"
    ORGANIZATION_SUSPENDED = "ORGANIZATION_SUSPENDED", "Organization Suspended"
    ORGANIZATION_REINSTATED = "ORGANIZATION_REINSTATED", "Organization Reinstated"
    JOB_MODERATION_APPROVED = "JOB_MODERATION_APPROVED", "Job Moderation Approved"
    JOB_MODERATION_REJECTED = "JOB_MODERATION_REJECTED", "Job Moderation Rejected"
    EMPLOYER_INVITATION_SENT = "EMPLOYER_INVITATION_SENT", "Employer Invitation Sent"
    EMPLOYER_INVITATION_RESENT = "EMPLOYER_INVITATION_RESENT", "Employer Invitation Resent"
    EMPLOYER_INVITATION_ACCEPTED = "EMPLOYER_INVITATION_ACCEPTED", "Employer Invitation Accepted"
    EMPLOYER_INVITATION_REVOKED = "EMPLOYER_INVITATION_REVOKED", "Employer Invitation Revoked"


APPLICATION_OUTBOX_EVENT_TYPES = (
    OutboxEventType.APPLICATION_SUBMITTED,
    OutboxEventType.APPLICATION_STATUS_CHANGED,
    OutboxEventType.APPLICATION_WITHDRAWN,
    OutboxEventType.CV_CONSENT_GRANTED,
    OutboxEventType.CV_CONSENT_REVOKED,
    OutboxEventType.INTERVIEW_SCHEDULED,
    OutboxEventType.INTERVIEW_UPDATED,
    OutboxEventType.OFFER_ISSUED,
    OutboxEventType.OFFER_ACCEPTED,
    OutboxEventType.OFFER_DECLINED,
    OutboxEventType.OFFER_WITHDRAWN,
)

ORGANIZATION_OUTBOX_EVENT_TYPES = (
    OutboxEventType.ORGANIZATION_APPROVED,
    OutboxEventType.ORGANIZATION_REJECTED,
    OutboxEventType.ORGANIZATION_SUSPENDED,
    OutboxEventType.ORGANIZATION_REINSTATED,
    OutboxEventType.EMPLOYER_INVITATION_SENT,
    OutboxEventType.EMPLOYER_INVITATION_RESENT,
    OutboxEventType.EMPLOYER_INVITATION_ACCEPTED,
    OutboxEventType.EMPLOYER_INVITATION_REVOKED,
)

JOB_MODERATION_OUTBOX_EVENT_TYPES = (
    OutboxEventType.JOB_MODERATION_APPROVED,
    OutboxEventType.JOB_MODERATION_REJECTED,
)

