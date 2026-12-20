"""Centralized, explicit state machines for JobApplication and ApplicationOffer."""
from __future__ import annotations

from dataclasses import dataclass

from apps.applications.constants import (
    TERMINAL_APPLICATION_STATUSES,
    TERMINAL_OFFER_STATUSES,
    ApplicationStatus,
    OfferStatus,
)


class ApplicationDomainError(Exception):
    """Base exception for application domain invariant violations."""


class ApplicationPermissionError(ApplicationDomainError):
    """Raised when an actor lacks authorization for an application operation."""


class ApplicationTransitionError(ApplicationDomainError):
    """Raised when an invalid or stale application/offer transition is attempted."""


class ApplicationEligibilityError(ApplicationDomainError):
    """Raised when a job, candidate, or CV is not eligible for application submission."""


class DuplicateApplicationError(ApplicationDomainError):
    """Raised when a candidate attempts to apply more than once to the same job."""


class DocumentAuthorizationError(ApplicationDomainError):
    """Raised when CV selection, consent, or employer document authorization fails."""


@dataclass(frozen=True)
class TransitionRule:
    """Declarative rule governing a single state transition."""

    actor_scope: str  # "CANDIDATE" | "EMPLOYER_RECRUITMENT" | "EMPLOYER_OFFER_MANAGER"
    require_reason: bool = False
    min_reason_length: int = 0


# Authoritative JobApplication transition table.
# - REJECTED and WITHDRAWN and HIRED are terminal (no outgoing transitions).
# - Direct employer transitions to OFFERED and HIRED are restricted to OWNER/ADMIN
#   (and in normal workflows are driven by the Offer lifecycle services).
APPLICATION_TRANSITIONS: dict[tuple[str, str], TransitionRule] = {
    # From SUBMITTED
    (ApplicationStatus.SUBMITTED, ApplicationStatus.UNDER_REVIEW): TransitionRule("EMPLOYER_RECRUITMENT"),
    (ApplicationStatus.SUBMITTED, ApplicationStatus.SHORTLISTED): TransitionRule("EMPLOYER_RECRUITMENT"),
    (ApplicationStatus.SUBMITTED, ApplicationStatus.REJECTED): TransitionRule(
        "EMPLOYER_RECRUITMENT", require_reason=True, min_reason_length=5
    ),
    (ApplicationStatus.SUBMITTED, ApplicationStatus.WITHDRAWN): TransitionRule("CANDIDATE"),
    # From UNDER_REVIEW
    (ApplicationStatus.UNDER_REVIEW, ApplicationStatus.SHORTLISTED): TransitionRule("EMPLOYER_RECRUITMENT"),
    (ApplicationStatus.UNDER_REVIEW, ApplicationStatus.INTERVIEW): TransitionRule("EMPLOYER_RECRUITMENT"),
    (ApplicationStatus.UNDER_REVIEW, ApplicationStatus.REJECTED): TransitionRule(
        "EMPLOYER_RECRUITMENT", require_reason=True, min_reason_length=5
    ),
    (ApplicationStatus.UNDER_REVIEW, ApplicationStatus.WITHDRAWN): TransitionRule("CANDIDATE"),
    # From SHORTLISTED
    (ApplicationStatus.SHORTLISTED, ApplicationStatus.INTERVIEW): TransitionRule("EMPLOYER_RECRUITMENT"),
    (ApplicationStatus.SHORTLISTED, ApplicationStatus.OFFERED): TransitionRule("EMPLOYER_OFFER_MANAGER"),
    (ApplicationStatus.SHORTLISTED, ApplicationStatus.REJECTED): TransitionRule(
        "EMPLOYER_RECRUITMENT", require_reason=True, min_reason_length=5
    ),
    (ApplicationStatus.SHORTLISTED, ApplicationStatus.WITHDRAWN): TransitionRule("CANDIDATE"),
    # From INTERVIEW
    (ApplicationStatus.INTERVIEW, ApplicationStatus.OFFERED): TransitionRule("EMPLOYER_OFFER_MANAGER"),
    (ApplicationStatus.INTERVIEW, ApplicationStatus.REJECTED): TransitionRule(
        "EMPLOYER_RECRUITMENT", require_reason=True, min_reason_length=5
    ),
    (ApplicationStatus.INTERVIEW, ApplicationStatus.WITHDRAWN): TransitionRule("CANDIDATE"),
    # From OFFERED
    (ApplicationStatus.OFFERED, ApplicationStatus.HIRED): TransitionRule("EMPLOYER_OFFER_MANAGER"),
    (ApplicationStatus.OFFERED, ApplicationStatus.REJECTED): TransitionRule(
        "EMPLOYER_RECRUITMENT", require_reason=True, min_reason_length=5
    ),
    (ApplicationStatus.OFFERED, ApplicationStatus.WITHDRAWN): TransitionRule("CANDIDATE"),
}


# Authoritative ApplicationOffer transition table (distinct from JobApplication).
OFFER_TRANSITIONS: dict[tuple[str, str], TransitionRule] = {
    (OfferStatus.DRAFT, OfferStatus.ISSUED): TransitionRule("EMPLOYER_OFFER_MANAGER"),
    (OfferStatus.DRAFT, OfferStatus.WITHDRAWN): TransitionRule("EMPLOYER_OFFER_MANAGER"),
    (OfferStatus.ISSUED, OfferStatus.ACCEPTED): TransitionRule("CANDIDATE"),
    (OfferStatus.ISSUED, OfferStatus.DECLINED): TransitionRule("CANDIDATE"),
    (OfferStatus.ISSUED, OfferStatus.WITHDRAWN): TransitionRule(
        "EMPLOYER_OFFER_MANAGER", require_reason=True, min_reason_length=5
    ),
    (OfferStatus.ISSUED, OfferStatus.EXPIRED): TransitionRule("SYSTEM"),
}


def get_application_transition_rule(from_status: str, to_status: str) -> TransitionRule:
    """Validate and return the transition rule for a JobApplication status change."""
    if from_status in TERMINAL_APPLICATION_STATUSES:
        raise ApplicationTransitionError(
            f"Application status '{from_status}' is terminal and cannot transition to '{to_status}'."
        )
    rule = APPLICATION_TRANSITIONS.get((from_status, to_status))
    if rule is None:
        raise ApplicationTransitionError(
            f"Transition from '{from_status}' to '{to_status}' is not permitted."
        )
    return rule


def get_offer_transition_rule(from_status: str, to_status: str) -> TransitionRule:
    """Validate and return the transition rule for an ApplicationOffer status change."""
    if from_status in TERMINAL_OFFER_STATUSES:
        raise ApplicationTransitionError(
            f"Offer status '{from_status}' is terminal and cannot transition to '{to_status}'."
        )
    rule = OFFER_TRANSITIONS.get((from_status, to_status))
    if rule is None:
        raise ApplicationTransitionError(
            f"Offer transition from '{from_status}' to '{to_status}' is not permitted."
        )
    return rule


def validate_transition_reason(rule: TransitionRule, reason: str) -> str:
    """Normalize and validate a transition reason against its TransitionRule."""
    cleaned = (reason or "").strip()
    if rule.require_reason and len(cleaned) < rule.min_reason_length:
        raise ApplicationTransitionError(
            f"A reason of at least {rule.min_reason_length} characters is required for this transition."
        )
    return cleaned[:1000]

