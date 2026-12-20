"""Public marketplace, employer job management, and superadmin moderation views."""
from uuid import UUID

from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.utils import timezone
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEmailVerified, IsEmployer, IsSuperAdmin
from apps.employers.models import EmployerMembership, OrganizationVerificationStatus
from apps.jobs.models import JobCategory, JobPosting, JobStatus, Skill
from apps.jobs.permissions import (
    CanManageOrganizationJob,
    get_user_active_organization_ids,
    resolve_authorized_membership,
)
from apps.jobs.search import get_public_jobs_queryset, search_public_jobs
from apps.jobs.serializers import (
    EmployerJobSerializer,
    EmployerJobWriteSerializer,
    JobCategorySerializer,
    JobModerationActionSerializer,
    JobRejectSerializer,
    PublicJobDetailSerializer,
    PublicJobListSerializer,
    SkillSerializer,
)
from apps.jobs.services import (
    JobDomainError,
    JobTransitionError,
    approve_job_posting,
    archive_job_posting,
    close_job_posting,
    create_job_draft,
    duplicate_job_posting,
    pause_job_posting,
    record_unique_job_view,
    reject_job_posting,
    reopen_job_posting,
    submit_job_for_publication,
    update_job_posting,
)
from apps.jobs.throttling import EmployerJobCreateThrottle, PublicJobSearchThrottle


class BoundedJobsPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50


# ---------------------------------------------------------------------------
# Public Marketplace Views
# ---------------------------------------------------------------------------


class PublicJobCategoryListView(APIView):
    """List active job categories with published job counts."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="List active job categories",
        responses={200: JobCategorySerializer(many=True)},
        tags=["Jobs (Public)"],
    )
    def get(self, request: Request) -> Response:
        now = timezone.now()
        categories = (
            JobCategory.objects.filter(is_active=True)
            .annotate(
                published_jobs_count=Count(
                    "jobs",
                    filter=Q(
                        jobs__status=JobStatus.PUBLISHED,
                        jobs__organization__verification_status=OrganizationVerificationStatus.VERIFIED,
                    )
                    & (Q(jobs__application_deadline__isnull=True) | Q(jobs__application_deadline__gt=now))
                    & (Q(jobs__expires_at__isnull=True) | Q(jobs__expires_at__gt=now)),
                )
            )
            .order_by("display_order", "name")
        )
        return Response(JobCategorySerializer(categories, many=True).data, status=status.HTTP_200_OK)


class PublicSkillListView(APIView):
    """Search and list candidate-selectable canonical skills (bounded, read-only)."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PublicJobSearchThrottle]

    @extend_schema(
        summary="List and search candidate-selectable skills",
        responses={200: SkillSerializer(many=True)},
        tags=["Jobs (Public)"],
    )
    def get(self, request: Request) -> Response:
        query = " ".join((request.query_params.get("q") or "").strip().split())[:80]
        raw_limit = request.query_params.get("limit", "20")
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            limit = 20
        limit = max(1, min(limit, 50))

        qs = Skill.objects.filter(is_candidate_selectable=True)
        if query:
            qs = (
                qs.filter(name__icontains=query)
                .annotate(
                    match_rank=Case(
                        When(name__istartswith=query, then=Value(0)),
                        default=Value(1),
                        output_field=IntegerField(),
                    )
                )
                .order_by("match_rank", "name")
            )
        else:
            qs = qs.order_by("name")

        return Response(SkillSerializer(qs[:limit], many=True).data, status=status.HTTP_200_OK)


class PublicJobListView(APIView):
    """Search and filter published, non-expired public jobs."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PublicJobSearchThrottle]

    @extend_schema(
        summary="Search and list published jobs",
        responses={200: PublicJobListSerializer(many=True)},
        tags=["Jobs (Public)"],
    )
    def get(self, request: Request) -> Response:
        qs = search_public_jobs(request.query_params.dict())
        paginator = BoundedJobsPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = PublicJobListSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class PublicJobDetailView(APIView):
    """Retrieve a single published, non-expired job by unique slug."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PublicJobSearchThrottle]

    @extend_schema(
        summary="Retrieve published job detail by slug",
        responses={200: PublicJobDetailSerializer},
        tags=["Jobs (Public)"],
    )
    def get(self, request: Request, slug: str) -> Response:
        job = get_public_jobs_queryset().filter(slug=slug).first()
        if not job:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)

        viewer_fp = PublicJobSearchThrottle().get_ident(request)
        if record_unique_job_view(job=job, viewer_fingerprint=viewer_fp):
            job.views_count += 1

        return Response(PublicJobDetailSerializer(job).data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Employer Job Management Views (Tenant-Isolated)
# ---------------------------------------------------------------------------


def _get_employer_job_or_404(request: Request, job_id: UUID, *, require_write: bool = False) -> tuple[JobPosting, EmployerMembership]:
    active_org_ids = get_user_active_organization_ids(request.user)
    job = (
        JobPosting.objects.select_related(
            "organization", "category", "province", "district", "municipality"
        )
        .prefetch_related("skills")
        .filter(id=job_id, organization_id__in=active_org_ids)
        .first()
    )
    if not job:
        raise NotFound("Job not found.")
    membership = resolve_authorized_membership(
        user=request.user,
        organization_id=job.organization_id,
        require_write=require_write,
    )
    return job, membership


class EmployerJobListCreateView(APIView):
    """List organization jobs or create a new job draft."""

    permission_classes = [IsEmployer, IsEmailVerified]

    def get_throttles(self):
        if self.request and self.request.method == "POST":
            return [EmployerJobCreateThrottle()]
        return []

    @extend_schema(
        summary="List employer organization jobs",
        responses={200: EmployerJobSerializer(many=True)},
        tags=["Jobs (Employer)"],
    )
    def get(self, request: Request) -> Response:
        org_param = (request.query_params.get("organization_id") or "").strip() or None
        if org_param:
            membership = resolve_authorized_membership(
                user=request.user,
                organization_id=org_param,
                require_write=False,
            )
            org_ids = [membership.organization_id]
        else:
            org_ids = get_user_active_organization_ids(request.user)

        qs = (
            JobPosting.objects.select_related(
                "organization", "category", "province", "district", "municipality"
            )
            .prefetch_related("skills")
            .filter(organization_id__in=org_ids)
            .order_by("-created_at")
        )
        status_filter = (request.query_params.get("status") or "").strip().upper()
        if status_filter in JobStatus.values:
            qs = qs.filter(status=status_filter)

        paginator = BoundedJobsPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(EmployerJobSerializer(page, many=True).data)

    @extend_schema(
        summary="Create a new job draft for an authorized organization",
        request=EmployerJobWriteSerializer,
        responses={201: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def post(self, request: Request) -> Response:
        serializer = EmployerJobWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = dict(serializer.validated_data)
        org_id = validated.pop("organization_id", None)
        skill_names = validated.pop("skills", None)

        membership = resolve_authorized_membership(
            user=request.user,
            organization_id=org_id,
            require_write=True,
        )
        try:
            job = create_job_draft(
                organization=membership.organization,
                actor=request.user,
                data=validated,
                skill_names=skill_names,
            )
        except JobDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        job.refresh_from_db()
        return Response(EmployerJobSerializer(job).data, status=status.HTTP_201_CREATED)


class EmployerJobDetailView(APIView):
    """Retrieve or update an organization's job posting."""

    permission_classes = [IsEmployer, IsEmailVerified, CanManageOrganizationJob]

    @extend_schema(
        summary="Retrieve an organization job",
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def get(self, request: Request, job_id: UUID) -> Response:
        job, _membership = _get_employer_job_or_404(request, job_id, require_write=False)
        self.check_object_permissions(request, job)
        return Response(EmployerJobSerializer(job).data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Update an editable organization job",
        request=EmployerJobWriteSerializer,
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def patch(self, request: Request, job_id: UUID) -> Response:
        job, _membership = _get_employer_job_or_404(request, job_id, require_write=True)
        self.check_object_permissions(request, job)
        serializer = EmployerJobWriteSerializer(job, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        validated = dict(serializer.validated_data)
        validated.pop("organization_id", None)  # Never allow moving a job across organizations
        skill_names = validated.pop("skills", None)

        try:
            updated = update_job_posting(
                job=job,
                actor=request.user,
                data=validated,
                skill_names=skill_names,
            )
        except JobDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EmployerJobSerializer(updated).data, status=status.HTTP_200_OK)


class EmployerJobSubmitView(APIView):
    permission_classes = [IsEmployer, IsEmailVerified]

    @extend_schema(
        summary="Submit job for publication or moderation review",
        request=None,
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def post(self, request: Request, job_id: UUID) -> Response:
        job, _membership = _get_employer_job_or_404(request, job_id, require_write=True)
        try:
            updated = submit_job_for_publication(job=job, actor=request.user)
        except JobDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerJobSerializer(updated).data, status=status.HTTP_200_OK)


class EmployerJobPauseView(APIView):
    permission_classes = [IsEmployer, IsEmailVerified]

    @extend_schema(
        summary="Pause a published job",
        request=JobModerationActionSerializer,
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def post(self, request: Request, job_id: UUID) -> Response:
        job, _membership = _get_employer_job_or_404(request, job_id, require_write=True)
        reason = str(request.data.get("reason", ""))
        try:
            updated = pause_job_posting(job=job, actor=request.user, reason=reason)
        except JobTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerJobSerializer(updated).data, status=status.HTTP_200_OK)


class EmployerJobReopenView(APIView):
    permission_classes = [IsEmployer, IsEmailVerified]

    @extend_schema(
        summary="Reopen a paused job",
        request=JobModerationActionSerializer,
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def post(self, request: Request, job_id: UUID) -> Response:
        job, _membership = _get_employer_job_or_404(request, job_id, require_write=True)
        reason = str(request.data.get("reason", ""))
        try:
            updated = reopen_job_posting(job=job, actor=request.user, reason=reason)
        except JobDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerJobSerializer(updated).data, status=status.HTTP_200_OK)


class EmployerJobCloseView(APIView):
    permission_classes = [IsEmployer, IsEmailVerified]

    @extend_schema(
        summary="Close a job posting",
        request=JobModerationActionSerializer,
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def post(self, request: Request, job_id: UUID) -> Response:
        job, _membership = _get_employer_job_or_404(request, job_id, require_write=True)
        reason = str(request.data.get("reason", ""))
        try:
            updated = close_job_posting(job=job, actor=request.user, reason=reason)
        except JobTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerJobSerializer(updated).data, status=status.HTTP_200_OK)


class EmployerJobArchiveView(APIView):
    permission_classes = [IsEmployer, IsEmailVerified]

    @extend_schema(
        summary="Archive an eligible job posting (owner/admin only)",
        request=None,
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def post(self, request: Request, job_id: UUID) -> Response:
        job, membership = _get_employer_job_or_404(request, job_id, require_write=True)
        try:
            updated = archive_job_posting(job=job, actor=request.user, membership=membership)
        except JobTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN if "owners or admins" in str(exc) else status.HTTP_400_BAD_REQUEST)
        return Response(EmployerJobSerializer(updated).data, status=status.HTTP_200_OK)


class EmployerJobDuplicateView(APIView):
    permission_classes = [IsEmployer, IsEmailVerified]
    throttle_classes = [EmployerJobCreateThrottle]

    @extend_schema(
        summary="Duplicate an existing organization job into a new draft",
        request=None,
        responses={201: EmployerJobSerializer},
        tags=["Jobs (Employer)"],
    )
    def post(self, request: Request, job_id: UUID) -> Response:
        job, _membership = _get_employer_job_or_404(request, job_id, require_write=True)
        try:
            cloned = duplicate_job_posting(job=job, actor=request.user)
        except JobDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerJobSerializer(cloned).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# Superadmin Moderation Views
# ---------------------------------------------------------------------------


class AdminJobModerationListView(APIView):
    """Superadmin job moderation queue."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="List jobs for superadmin moderation",
        responses={200: EmployerJobSerializer(many=True)},
        tags=["Jobs (Admin)"],
    )
    def get(self, request: Request) -> Response:
        status_filter = (request.query_params.get("status") or JobStatus.PENDING_REVIEW).strip().upper()
        qs = (
            JobPosting.objects.select_related(
                "organization", "category", "province", "district", "municipality"
            )
            .prefetch_related("skills")
            .order_by("-created_at")
        )
        if status_filter in JobStatus.values:
            qs = qs.filter(status=status_filter)
        paginator = BoundedJobsPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(EmployerJobSerializer(page, many=True).data)


class AdminJobApproveView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Approve and publish a pending job",
        request=JobModerationActionSerializer,
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Admin)"],
    )
    def post(self, request: Request, job_id: UUID) -> Response:
        job = JobPosting.objects.filter(id=job_id).first()
        if not job:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
        reason = str(request.data.get("reason", ""))
        try:
            updated = approve_job_posting(job=job, admin_user=request.user, reason=reason)
        except JobDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerJobSerializer(updated).data, status=status.HTTP_200_OK)


class AdminJobRejectView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Reject a pending job with mandatory reason",
        request=JobRejectSerializer,
        responses={200: EmployerJobSerializer},
        tags=["Jobs (Admin)"],
    )
    def post(self, request: Request, job_id: UUID) -> Response:
        job = JobPosting.objects.filter(id=job_id).first()
        if not job:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = JobRejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated = reject_job_posting(
                job=job,
                admin_user=request.user,
                reason=serializer.validated_data["reason"],
            )
        except JobDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerJobSerializer(updated).data, status=status.HTTP_200_OK)

