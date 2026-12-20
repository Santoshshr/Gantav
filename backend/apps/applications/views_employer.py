"""Tenant-isolated employer recruitment DRF API views and 7-gate CV download endpoint."""
from __future__ import annotations

from uuid import UUID

from django.db.models import Count
from django.http import FileResponse
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEmailVerified, IsEmployer
from apps.applications.constants import ApplicationStatus, OfferStatus
from apps.applications.models import (
    ApplicationInterview,
    ApplicationOffer,
    JobApplication,
)
from apps.applications.permissions import (
    EMPLOYER_READ_ROLES,
    OFFER_MANAGER_ROLES,
    RECRUITMENT_ACTOR_ROLES,
    require_employer_application_membership,
)
from apps.applications.serializers_employer import (
    EmployerApplicationDetailSerializer,
    EmployerApplicationListSerializer,
    EmployerApplicationTransitionSerializer,
    EmployerCvDownloadResponseSerializer,
    EmployerInternalNoteCreateSerializer,
    EmployerInternalNoteSerializer,
    EmployerInterviewCancelSerializer,
    EmployerInterviewCreateSerializer,
    EmployerInterviewSerializer,
    EmployerInterviewUpdateSerializer,
    EmployerOfferCreateSerializer,
    EmployerOfferSerializer,
    EmployerOfferWithdrawSerializer,
)
from apps.applications.services import (
    add_internal_note,
    cancel_interview,
    create_offer_draft,
    issue_offer,
    list_internal_notes_for_employer,
    prepare_employer_cv_download,
    schedule_interview,
    transition_application_status,
    update_interview,
    validate_timezone_name,
    withdraw_offer,
)
from apps.applications.state_machine import (
    ApplicationDomainError,
    ApplicationPermissionError,
    ApplicationTransitionError,
    DocumentAuthorizationError,
)
from apps.applications.throttling import (
    EmployerCvDownloadThrottle,
    EmployerRecruitmentActionThrottle,
)
from apps.applications.views import BoundedApplicationsPagination
from apps.employers.models import EmployerMembership
from apps.jobs.permissions import (
    get_user_active_organization_ids,
    resolve_authorized_membership,
)
from apps.storage.backends import StorageConfigurationError, StorageOperationError


def _get_employer_application_or_404(
    request: Request,
    application_id: UUID,
    *,
    allowed_roles: tuple[str, ...] = EMPLOYER_READ_ROLES,
    allow_rejected_org: bool = True,
) -> tuple[JobApplication, EmployerMembership]:
    """Resolve an application strictly within the user's active employer organizations.

    Returns 404 for applications outside the user's active organizations to prevent
    cross-tenant enumeration, and 403 when the user is an active org member whose role
    (or org verification state) lacks permission for the requested action.
    """
    active_org_ids = get_user_active_organization_ids(request.user)
    app = (
        JobApplication.objects.select_related(
            "job",
            "job__organization",
            "job__category",
            "candidate_profile",
            "selected_document",
            "selected_document__document",
        )
        .filter(id=application_id, job__organization_id__in=active_org_ids)
        .first()
    )
    if app is None:
        raise NotFound("Application not found.")

    membership = require_employer_application_membership(
        user=request.user,
        application=app,
        allowed_roles=allowed_roles,
        allow_rejected_org=allow_rejected_org,
    )
    return app, membership


class EmployerApplicationListView(APIView):
    """Organization-scoped paginated list of job applications with status summary counts."""

    permission_classes = [IsEmployer, IsEmailVerified]

    @extend_schema(
        summary="List applications for authorized employer organization jobs",
        parameters=[
            OpenApiParameter(name="organization_id", description="Active organization UUID", required=False, type=str),
            OpenApiParameter(name="job_id", description="Filter by owned job UUID", required=False, type=str),
            OpenApiParameter(name="status", description="Filter by application status", required=False, type=str),
            OpenApiParameter(name="category", description="Filter by job category slug", required=False, type=str),
            OpenApiParameter(name="submitted_after", description="ISO date/datetime lower bound", required=False, type=str),
            OpenApiParameter(name="submitted_before", description="ISO date/datetime upper bound", required=False, type=str),
        ],
        responses={200: EmployerApplicationListSerializer(many=True)},
        tags=["Applications (Employer)"],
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
            role_by_org = {membership.organization_id: membership.role}
        else:
            memberships = list(
                EmployerMembership.objects.filter(user=request.user, is_active=True).only(
                    "organization_id", "role"
                )
            )
            org_ids = [m.organization_id for m in memberships]
            role_by_org = {m.organization_id: m.role for m in memberships}

        base_qs = (
            JobApplication.objects.select_related(
                "job",
                "job__organization",
                "job__category",
                "selected_document",
            )
            .filter(job__organization_id__in=org_ids)
            .order_by("-submitted_at")
        )

        # Organization-scoped status counts (never broadened by client params)
        raw_counts = base_qs.values("status").annotate(total=Count("id"))
        status_counts = {row["status"]: row["total"] for row in raw_counts}

        qs = base_qs
        job_id_param = (request.query_params.get("job_id") or "").strip()
        if job_id_param:
            try:
                qs = qs.filter(job_id=UUID(job_id_param))
            except ValueError:
                return Response({"detail": "Invalid job_id parameter."}, status=status.HTTP_400_BAD_REQUEST)

        status_filter = (request.query_params.get("status") or "").strip().upper()
        if status_filter in ApplicationStatus.values:
            qs = qs.filter(status=status_filter)

        category_slug = (request.query_params.get("category") or "").strip().lower()
        if category_slug:
            qs = qs.filter(job__category__slug=category_slug)

        submitted_after = (request.query_params.get("submitted_after") or "").strip()
        if submitted_after:
            dt = parse_datetime(submitted_after)
            if dt is not None:
                qs = qs.filter(submitted_at__gte=dt)
            else:
                d = parse_date(submitted_after)
                if d is not None:
                    qs = qs.filter(submitted_at__date__gte=d)

        submitted_before = (request.query_params.get("submitted_before") or "").strip()
        if submitted_before:
            dt = parse_datetime(submitted_before)
            if dt is not None:
                qs = qs.filter(submitted_at__lte=dt)
            else:
                d = parse_date(submitted_before)
                if d is not None:
                    qs = qs.filter(submitted_at__date__lte=d)

        paginator = BoundedApplicationsPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serialized = [
            EmployerApplicationListSerializer(
                item,
                context={"membership_role": role_by_org.get(item.job.organization_id)},
            ).data
            for item in (page or [])
        ]
        response = paginator.get_paginated_response(serialized)
        response.data["status_counts"] = status_counts
        return response


class EmployerApplicationDetailView(APIView):
    """Retrieve a single organization-scoped application detail (no signed URLs)."""

    permission_classes = [IsEmployer, IsEmailVerified]

    @extend_schema(
        summary="Retrieve organization-scoped application detail",
        responses={
            200: EmployerApplicationDetailSerializer,
            403: OpenApiResponse(description="Forbidden."),
            404: OpenApiResponse(description="Application not found."),
        },
        tags=["Applications (Employer)"],
    )
    def get(self, request: Request, application_id: UUID) -> Response:
        try:
            app, membership = _get_employer_application_or_404(
                request,
                application_id,
                allowed_roles=EMPLOYER_READ_ROLES,
                allow_rejected_org=True,
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        data = EmployerApplicationDetailSerializer(
            app,
            context={"membership_role": membership.role},
        ).data
        return Response(data, status=status.HTTP_200_OK)


class EmployerApplicationTransitionView(APIView):
    """Transition an application status through the centralized state machine."""

    permission_classes = [IsEmployer, IsEmailVerified]
    throttle_classes = [EmployerRecruitmentActionThrottle]

    @extend_schema(
        summary="Transition application status via centralized state machine",
        request=EmployerApplicationTransitionSerializer,
        responses={
            200: EmployerApplicationDetailSerializer,
            400: OpenApiResponse(description="Invalid or stale state transition."),
            403: OpenApiResponse(description="Role not permitted for target transition."),
            404: OpenApiResponse(description="Application not found."),
        },
        tags=["Applications (Employer)"],
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        serializer = EmployerApplicationTransitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            app, membership = _get_employer_application_or_404(
                request,
                application_id,
                allowed_roles=RECRUITMENT_ACTOR_ROLES,
                allow_rejected_org=False,
            )
            updated = transition_application_status(
                application=app,
                to_status=serializer.validated_data["to_status"],
                actor=request.user,
                reason=str(serializer.validated_data.get("reason") or ""),
                expected_from_status=serializer.validated_data.get("expected_from_status"),
                correlation_id=(request.headers.get("X-Request-ID") or "").strip()[:64],
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationTransitionError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            EmployerApplicationDetailSerializer(
                updated,
                context={"membership_role": membership.role},
            ).data,
            status=status.HTTP_200_OK,
        )


class EmployerApplicationNotesView(APIView):
    """List or append employer-only internal recruitment notes."""

    permission_classes = [IsEmployer, IsEmailVerified]

    def get_throttles(self):
        if self.request and self.request.method == "POST":
            return [EmployerRecruitmentActionThrottle()]
        return []

    @extend_schema(
        summary="List employer-only internal notes for an application",
        responses={200: EmployerInternalNoteSerializer(many=True)},
        tags=["Applications (Employer)"],
    )
    def get(self, request: Request, application_id: UUID) -> Response:
        try:
            app, _membership = _get_employer_application_or_404(
                request,
                application_id,
                allowed_roles=EMPLOYER_READ_ROLES,
                allow_rejected_org=True,
            )
            notes = list_internal_notes_for_employer(application=app, user=request.user)
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        return Response(EmployerInternalNoteSerializer(notes, many=True).data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Append an employer-only internal note (OWNER/ADMIN/RECRUITER)",
        request=EmployerInternalNoteCreateSerializer,
        responses={201: EmployerInternalNoteSerializer},
        tags=["Applications (Employer)"],
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        serializer = EmployerInternalNoteCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            app, _membership = _get_employer_application_or_404(
                request,
                application_id,
                allowed_roles=RECRUITMENT_ACTOR_ROLES,
                allow_rejected_org=False,
            )
            note = add_internal_note(
                application=app,
                author=request.user,
                body=serializer.validated_data["body"],
                correlation_id=(request.headers.get("X-Request-ID") or "").strip()[:64],
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ApplicationDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EmployerInternalNoteSerializer(note).data, status=status.HTTP_201_CREATED)


class EmployerApplicationInterviewsView(APIView):
    """List or schedule interviews for an organization-scoped application."""

    permission_classes = [IsEmployer, IsEmailVerified]

    def get_throttles(self):
        if self.request and self.request.method == "POST":
            return [EmployerRecruitmentActionThrottle()]
        return []

    @extend_schema(
        summary="List interviews for an application",
        responses={200: EmployerInterviewSerializer(many=True)},
        tags=["Applications (Employer)"],
    )
    def get(self, request: Request, application_id: UUID) -> Response:
        try:
            app, membership = _get_employer_application_or_404(
                request,
                application_id,
                allowed_roles=EMPLOYER_READ_ROLES,
                allow_rejected_org=True,
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        interviews = app.interviews.select_related("organizer").order_by("scheduled_start")
        return Response(
            EmployerInterviewSerializer(
                interviews,
                many=True,
                context={"membership_role": membership.role},
            ).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        summary="Schedule an interview (OWNER/ADMIN/RECRUITER)",
        request=EmployerInterviewCreateSerializer,
        responses={201: EmployerInterviewSerializer},
        tags=["Applications (Employer)"],
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        serializer = EmployerInterviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        try:
            app, _membership = _get_employer_application_or_404(
                request,
                application_id,
                allowed_roles=RECRUITMENT_ACTOR_ROLES,
                allow_rejected_org=False,
            )
            tz_name = validate_timezone_name(str(validated.get("timezone_name") or "Asia/Kathmandu"))
            interview = schedule_interview(
                application=app,
                organizer=request.user,
                stage_name=validated["stage_name"],
                mode=validated["mode"],
                scheduled_start=validated["scheduled_start"],
                scheduled_end=validated["scheduled_end"],
                timezone_name=tz_name,
                location_or_instructions=str(validated.get("location_or_instructions") or ""),
                advance_to_interview_status=bool(validated.get("advance_to_interview_status", False)),
                correlation_id=(request.headers.get("X-Request-ID") or "").strip()[:64],
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationTransitionError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EmployerInterviewSerializer(interview).data, status=status.HTTP_201_CREATED)


def _get_employer_interview_or_404(request: Request, interview_id: UUID) -> ApplicationInterview:
    active_org_ids = get_user_active_organization_ids(request.user)
    interview = (
        ApplicationInterview.objects.select_related(
            "application",
            "application__job",
            "application__job__organization",
            "organizer",
        )
        .filter(id=interview_id, application__job__organization_id__in=active_org_ids)
        .first()
    )
    if interview is None:
        raise NotFound("Interview not found.")
    return interview


class EmployerInterviewUpdateView(APIView):
    """Update an organization-scoped interview (OWNER/ADMIN/RECRUITER)."""

    permission_classes = [IsEmployer, IsEmailVerified]
    throttle_classes = [EmployerRecruitmentActionThrottle]

    @extend_schema(
        summary="Update an interview record",
        request=EmployerInterviewUpdateSerializer,
        responses={200: EmployerInterviewSerializer},
        tags=["Applications (Employer)"],
    )
    def patch(self, request: Request, interview_id: UUID) -> Response:
        serializer = EmployerInterviewUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        interview = _get_employer_interview_or_404(request, interview_id)
        try:
            updated = update_interview(
                interview=interview,
                actor=request.user,
                data=dict(serializer.validated_data),
                correlation_id=(request.headers.get("X-Request-ID") or "").strip()[:64],
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationTransitionError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EmployerInterviewSerializer(updated).data, status=status.HTTP_200_OK)


class EmployerInterviewCancelView(APIView):
    """Cancel an organization-scoped interview (OWNER/ADMIN/RECRUITER)."""

    permission_classes = [IsEmployer, IsEmailVerified]
    throttle_classes = [EmployerRecruitmentActionThrottle]

    @extend_schema(
        summary="Cancel an interview",
        request=EmployerInterviewCancelSerializer,
        responses={200: EmployerInterviewSerializer},
        tags=["Applications (Employer)"],
    )
    def post(self, request: Request, interview_id: UUID) -> Response:
        serializer = EmployerInterviewCancelSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        interview = _get_employer_interview_or_404(request, interview_id)
        try:
            cancelled = cancel_interview(
                interview=interview,
                actor=request.user,
                reason=str(serializer.validated_data.get("reason") or ""),
                correlation_id=(request.headers.get("X-Request-ID") or "").strip()[:64],
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationTransitionError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EmployerInterviewSerializer(cancelled).data, status=status.HTTP_200_OK)


class EmployerApplicationOffersView(APIView):
    """List formal offers or create an offer DRAFT (OWNER/ADMIN only for write)."""

    permission_classes = [IsEmployer, IsEmailVerified]

    def get_throttles(self):
        if self.request and self.request.method == "POST":
            return [EmployerRecruitmentActionThrottle()]
        return []

    @extend_schema(
        summary="List offers for an application (DRAFT offers restricted to OWNER/ADMIN)",
        responses={200: EmployerOfferSerializer(many=True)},
        tags=["Applications (Employer)"],
    )
    def get(self, request: Request, application_id: UUID) -> Response:
        try:
            app, membership = _get_employer_application_or_404(
                request,
                application_id,
                allowed_roles=EMPLOYER_READ_ROLES,
                allow_rejected_org=True,
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        qs = app.offers.order_by("-created_at")
        if membership.role not in OFFER_MANAGER_ROLES:
            qs = qs.exclude(status=OfferStatus.DRAFT)
        return Response(EmployerOfferSerializer(qs, many=True).data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Create a formal offer draft (OWNER/ADMIN only)",
        request=EmployerOfferCreateSerializer,
        responses={201: EmployerOfferSerializer},
        tags=["Applications (Employer)"],
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        serializer = EmployerOfferCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        try:
            app, _membership = _get_employer_application_or_404(
                request,
                application_id,
                allowed_roles=OFFER_MANAGER_ROLES,
                allow_rejected_org=False,
            )
            offer = create_offer_draft(
                application=app,
                actor=request.user,
                salary_amount=validated["salary_amount"],
                salary_currency=validated["salary_currency"],
                salary_period=validated["salary_period"],
                start_date=validated.get("start_date"),
                expires_at=validated.get("expires_at"),
                terms_summary=str(validated.get("terms_summary") or ""),
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationTransitionError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EmployerOfferSerializer(offer).data, status=status.HTTP_201_CREATED)


def _get_employer_offer_or_404(request: Request, offer_id: UUID) -> ApplicationOffer:
    active_org_ids = get_user_active_organization_ids(request.user)
    offer = (
        ApplicationOffer.objects.select_related(
            "application",
            "application__job",
            "application__job__organization",
        )
        .filter(id=offer_id, application__job__organization_id__in=active_org_ids)
        .first()
    )
    if offer is None:
        raise NotFound("Offer not found.")
    return offer


class EmployerOfferIssueView(APIView):
    """Issue a formal DRAFT offer (OWNER/ADMIN only)."""

    permission_classes = [IsEmployer, IsEmailVerified]
    throttle_classes = [EmployerRecruitmentActionThrottle]

    @extend_schema(
        summary="Issue a formal offer draft (OWNER/ADMIN only)",
        request=None,
        responses={200: EmployerOfferSerializer},
        tags=["Applications (Employer)"],
    )
    def post(self, request: Request, offer_id: UUID) -> Response:
        offer = _get_employer_offer_or_404(request, offer_id)
        try:
            issued = issue_offer(
                offer=offer,
                actor=request.user,
                correlation_id=(request.headers.get("X-Request-ID") or "").strip()[:64],
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationTransitionError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EmployerOfferSerializer(issued).data, status=status.HTTP_200_OK)


class EmployerOfferWithdrawView(APIView):
    """Withdraw a DRAFT or ISSUED offer (OWNER/ADMIN only)."""

    permission_classes = [IsEmployer, IsEmailVerified]
    throttle_classes = [EmployerRecruitmentActionThrottle]

    @extend_schema(
        summary="Withdraw a formal offer (OWNER/ADMIN only)",
        request=EmployerOfferWithdrawSerializer,
        responses={200: EmployerOfferSerializer},
        tags=["Applications (Employer)"],
    )
    def post(self, request: Request, offer_id: UUID) -> Response:
        serializer = EmployerOfferWithdrawSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        offer = _get_employer_offer_or_404(request, offer_id)
        try:
            withdrawn = withdraw_offer(
                offer=offer,
                actor=request.user,
                reason=str(serializer.validated_data.get("reason") or ""),
                correlation_id=(request.headers.get("X-Request-ID") or "").strip()[:64],
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationTransitionError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(EmployerOfferSerializer(withdrawn).data, status=status.HTTP_200_OK)


class EmployerApplicationCvDownloadView(APIView):
    """Seven-gate authorized employer CV download issuing a short-lived (90s) R2 URL or local stream."""

    permission_classes = [IsEmployer, IsEmailVerified]
    throttle_classes = [EmployerCvDownloadThrottle]

    @extend_schema(
        summary="Authorize and generate a short-lived (90s) private CV download URL",
        request=None,
        responses={
            200: EmployerCvDownloadResponseSerializer,
            403: OpenApiResponse(description="Role denied, consent revoked, or document ineligible."),
            404: OpenApiResponse(description="Application not found in authorized organizations."),
            429: OpenApiResponse(description="CV download rate limit exceeded."),
            503: OpenApiResponse(description="Private storage temporarily unavailable."),
        },
        tags=["Applications (Employer)"],
    )
    def post(self, request: Request, application_id: UUID) -> Response | FileResponse:
        # Cross-tenant applications strictly return 404 before invoking CV authorization
        active_org_ids = get_user_active_organization_ids(request.user)
        app = (
            JobApplication.objects.select_related("job", "job__organization")
            .filter(id=application_id, job__organization_id__in=active_org_ids)
            .first()
        )
        if app is None:
            raise NotFound("Application not found.")

        correlation_id = (request.headers.get("X-Request-ID") or "").strip()[:64]
        try:
            artifact = prepare_employer_cv_download(
                user=request.user,
                application=app,
                correlation_id=correlation_id,
            )
        except (ApplicationPermissionError, DocumentAuthorizationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (StorageConfigurationError, StorageOperationError):
            return Response(
                {"detail": "Private document storage is temporarily unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if artifact.signed_url is not None:
            payload = {
                "download_url": artifact.signed_url,
                "expires_in": artifact.expires_in,
                "filename": artifact.filename,
                "mime_type": artifact.mime_type,
                "access_log_id": artifact.access_log.id,
            }
            response = Response(
                EmployerCvDownloadResponseSerializer(payload).data,
                status=status.HTTP_200_OK,
            )
            response["Cache-Control"] = "private, no-store, max-age=0"
            response["Pragma"] = "no-cache"
            response["X-Content-Type-Options"] = "nosniff"
            return response

        file_response = FileResponse(
            artifact.stream,
            as_attachment=True,
            filename=artifact.filename,
            content_type=artifact.mime_type,
        )
        file_response["Cache-Control"] = "private, no-store, max-age=0"
        file_response["Pragma"] = "no-cache"
        file_response["X-Content-Type-Options"] = "nosniff"
        return file_response

