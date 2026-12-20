"""Domain authorization helpers for tenant-isolated recruitment and CV access boundaries."""
from __future__ import annotations

from dataclasses import dataclass

from apps.accounts.models import User, UserRole
from apps.applications.constants import (
    CV_ELIGIBLE_JOB_STATUSES,
    CV_INELIGIBLE_APPLICATION_STATUSES,
    ApplicationStatus,
)
from apps.applications.models import ApplicationDocument, JobApplication
from apps.applications.state_machine import (
    ApplicationPermissionError,
    DocumentAuthorizationError,
)
from apps.employers.models import (
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
    OrganizationVerificationStatus,
)
from apps.jobs.models import JobPosting
from apps.storage.models import CandidateDocument

RECRUITMENT_ACTOR_ROLES = (
    MembershipRole.OWNER,
    MembershipRole.ADMIN,
    MembershipRole.RECRUITER,
)
OFFER_MANAGER_ROLES = (
    MembershipRole.OWNER,
    MembershipRole.ADMIN,
)
CV_ACCESS_ROLES = (
    MembershipRole.OWNER,
    MembershipRole.ADMIN,
    MembershipRole.RECRUITER,
)
EMPLOYER_READ_ROLES = (
    MembershipRole.OWNER,
    MembershipRole.ADMIN,
    MembershipRole.RECRUITER,
    MembershipRole.VIEWER,
)


@dataclass(frozen=True)
class AuthorizedCVAccessContext:
    """Verified authorization decision for future Phase 6.4 signed URL generation.

    Note: Presigned R2 URLs issued in Phase 6.4 cannot be revoked immediately after
    issuance; Phase 6.4 must use short TTLs (60-120s) and re-run this check before
    every single URL issuance.
    """

    application: JobApplication
    application_document: ApplicationDocument
    document: CandidateDocument
    membership: EmployerMembership


def require_verified_job_seeker(user: User) -> None:
    """Verify actor is an active, email-verified JOB_SEEKER."""
    if not user or not user.is_authenticated or not user.is_account_usable:
        raise ApplicationPermissionError("An active authenticated account is required.")
    if user.role != UserRole.JOB_SEEKER:
        raise ApplicationPermissionError("Only job seekers may perform this action.")
    if not user.is_email_verified:
        raise ApplicationPermissionError("Email verification is required to perform this action.")


def require_application_candidate_owner(user: User, application: JobApplication) -> None:
    """Verify actor is the verified job seeker who owns the given application."""
    require_verified_job_seeker(user)
    if application.candidate_profile.user_id != user.id:
        raise ApplicationPermissionError("You do not have permission to access this application.")


def require_employer_application_membership(
    *,
    user: User,
    application: JobApplication,
    allowed_roles: tuple[str, ...] = RECRUITMENT_ACTOR_ROLES,
    allow_rejected_org: bool = False,
    locked_organization: EmployerOrganization | None = None,
    locked_membership: EmployerMembership | None = None,
) -> EmployerMembership:
    """Verify active, email-verified employer membership in the job's owning organization."""
    if not user or not user.is_authenticated or not user.is_account_usable:
        raise ApplicationPermissionError("An active authenticated employer account is required.")
    if user.role != UserRole.EMPLOYER:
        raise ApplicationPermissionError("Employer access is required.")
    if not user.is_email_verified:
        raise ApplicationPermissionError("Email verification is required to perform this action.")

    organization = locked_organization or application.job.organization
    if locked_membership is not None:
        membership = locked_membership if locked_membership.is_active else None
    else:
        membership = (
            EmployerMembership.objects.select_related("organization")
            .filter(
                user=user,
                organization_id=organization.id,
                is_active=True,
            )
            .first()
        )
    if not membership:
        raise ApplicationPermissionError(
            "You do not have active membership in the organization that owns this job."
        )
    if not allow_rejected_org and organization.verification_status in (
        OrganizationVerificationStatus.REJECTED,
        OrganizationVerificationStatus.SUSPENDED,
    ):
        raise ApplicationPermissionError(
            "Rejected or suspended organizations cannot perform this recruitment action."
        )
    if membership.role not in allowed_roles:
        raise ApplicationPermissionError(
            f"Your organization role '{membership.role}' is not permitted to perform this action."
        )
    return membership


def verify_employer_cv_access_authorization(
    *,
    user: User,
    application: JobApplication,
    lock_for_update: bool = False,
    locked_organization: EmployerOrganization | None = None,
    locked_job: JobPosting | None = None,
    locked_membership: EmployerMembership | None = None,
    locked_document: CandidateDocument | None = None,
    locked_app_doc: ApplicationDocument | None = None,
) -> AuthorizedCVAccessContext:
    """Enforce all 7 security gates required before any employer CV download.

    Viewing a JobApplication NEVER implies CV access. Every download request must invoke
    this check immediately before generating a short-lived signed URL or local stream.

    Canonical lock order (when `lock_for_update=True` inside an active atomic block):
      EmployerOrganization -> JobPosting -> EmployerMembership ->
      CandidateDocument -> JobApplication -> ApplicationDocument

    Locking CandidateDocument BEFORE ApplicationDocument matches `apps.storage.services`
    deletion/replacement paths and prevents AB-BA PostgreSQL deadlocks.
    """
    # Gates 1, 2, 3: Active verified employer + active membership in job's org + non-VIEWER role
    org = locked_organization
    job = locked_job
    membership = locked_membership
    app = application

    if lock_for_update and org is None:
        # Acquire locks in canonical order if caller did not already pre-lock them
        ref = (
            JobApplication.objects.select_related("job", "selected_document")
            .only("id", "job_id", "job__organization_id", "selected_document__document_id")
            .get(pk=application.pk)
        )
        org = EmployerOrganization.objects.select_for_update().get(pk=ref.job.organization_id)
        job = JobPosting.objects.select_for_update().get(pk=ref.job_id)
        membership = (
            EmployerMembership.objects.select_for_update()
            .filter(user=user, organization_id=org.id, is_active=True)
            .first()
        )
        ref_doc_id = None
        try:
            ref_doc_id = ref.selected_document.document_id
        except ApplicationDocument.DoesNotExist:
            ref_doc_id = None
        if ref_doc_id is not None and locked_document is None:
            locked_document = CandidateDocument.objects.select_for_update().filter(pk=ref_doc_id).first()
        app = JobApplication.objects.select_for_update(of=("self",)).get(pk=application.pk)
        locked_app_doc = (
            ApplicationDocument.objects.select_for_update(of=("self",))
            .filter(application_id=app.id)
            .first()
        )

    effective_job = job or app.job
    effective_org = org or effective_job.organization

    verified_membership = require_employer_application_membership(
        user=user,
        application=app,
        allowed_roles=CV_ACCESS_ROLES,
        allow_rejected_org=False,
        locked_organization=effective_org,
        locked_membership=membership,
    )

    # Gate 7: Application & Job lifecycle eligibility (explicit allowlist for jobs; immediate denial for REJECTED/WITHDRAWN)
    if app.status == ApplicationStatus.WITHDRAWN:
        raise DocumentAuthorizationError("CV access is not permitted for withdrawn applications.")
    if app.status == ApplicationStatus.REJECTED:
        raise DocumentAuthorizationError("CV access is not permitted for rejected applications.")
    if app.status in CV_INELIGIBLE_APPLICATION_STATUSES:
        raise DocumentAuthorizationError("CV access is not permitted for this application status.")
    if effective_job.status not in CV_ELIGIBLE_JOB_STATUSES:
        raise DocumentAuthorizationError(
            f"CV access is not permitted for jobs in '{effective_job.status}' status."
        )

    # Gate 5: Application-specific document link & active non-revoked consent
    if locked_app_doc is not None:
        app_doc = locked_app_doc
        if locked_document is not None and app_doc.document_id == locked_document.id:
            app_doc.document = locked_document
        elif app_doc.document_id is not None:
            app_doc.document = CandidateDocument.objects.filter(pk=app_doc.document_id).first()
    else:
        app_doc = (
            ApplicationDocument.objects.select_related("document")
            .filter(application_id=app.id)
            .first()
        )

    if app_doc is None:
        raise DocumentAuthorizationError("No CV document is attached to this application.")
    if app_doc.candidate_profile_id != app.candidate_profile_id:
        raise DocumentAuthorizationError("Document ownership does not match the application candidate.")
    if not app_doc.has_active_consent:
        raise DocumentAuthorizationError("Candidate CV-sharing consent is not active for this application.")

    # Gate 6: Authoritative CandidateDocument still clean, active, owned, and unchanged
    if not app_doc.is_document_integrity_valid() or app_doc.document is None:
        raise DocumentAuthorizationError(
            "The selected CV document is no longer active, clean, or intact for download."
        )

    return AuthorizedCVAccessContext(
        application=app,
        application_document=app_doc,
        document=app_doc.document,
        membership=verified_membership,
    )

