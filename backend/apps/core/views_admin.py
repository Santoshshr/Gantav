"""Superadmin platform overview metrics and recent moderation activity API."""
from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSuperAdmin
from apps.applications.models import JobApplication
from apps.candidates.models import JobSeekerProfile
from apps.employers.models import (
    EmployerOrganization,
    EmployerOrganizationAuditLog,
    OrganizationVerificationStatus,
)
from apps.employers.serializers_admin import AdminEmployerAuditLogSerializer
from apps.jobs.models import JobPosting, JobStatus


class AdminOverviewView(APIView):
    """Aggregated platform metrics and recent employer moderation activity for Superadmins."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Get superadmin platform overview metrics and recent activity",
        tags=["Overview (Admin)"],
    )
    def get(self, request: Request) -> Response:
        org_counts = EmployerOrganization.objects.aggregate(
            total_organizations=Count("id"),
            pending_verifications=Count(
                "id", filter=Q(verification_status=OrganizationVerificationStatus.PENDING)
            ),
            verified_organizations=Count(
                "id", filter=Q(verification_status=OrganizationVerificationStatus.VERIFIED)
            ),
            suspended_organizations=Count(
                "id", filter=Q(verification_status=OrganizationVerificationStatus.SUSPENDED)
            ),
        )
        job_counts = JobPosting.objects.aggregate(
            pending_jobs=Count("id", filter=Q(status=JobStatus.PENDING_REVIEW)),
            published_jobs=Count("id", filter=Q(status=JobStatus.PUBLISHED)),
        )
        total_candidates = JobSeekerProfile.objects.count()
        total_applications = JobApplication.objects.count()

        recent_audit_logs = list(
            EmployerOrganizationAuditLog.objects.select_related("organization", "actor").order_by(
                "-created_at"
            )[:10]
        )

        return Response(
            {
                "metrics": {
                    "total_candidates": total_candidates,
                    "total_organizations": org_counts["total_organizations"],
                    "pending_verifications": org_counts["pending_verifications"],
                    "verified_organizations": org_counts["verified_organizations"],
                    "suspended_organizations": org_counts["suspended_organizations"],
                    "pending_jobs": job_counts["pending_jobs"],
                    "published_jobs": job_counts["published_jobs"],
                    "total_applications": total_applications,
                },
                "recent_employer_audit_logs": AdminEmployerAuditLogSerializer(
                    recent_audit_logs, many=True
                ).data,
            },
            status=status.HTTP_200_OK,
        )

