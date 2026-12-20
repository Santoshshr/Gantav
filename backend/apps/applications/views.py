"""Candidate-facing DRF API views for job applications, consent revocation, and withdrawal."""
from __future__ import annotations

from uuid import UUID

from django.db.models import Prefetch
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEmailVerified, IsJobSeeker
from apps.applications.constants import ApplicationStatus, OfferStatus
from apps.applications.models import (
    ApplicationDocument,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationStatusHistory,
    JobApplication,
)
from apps.applications.serializers import (
    ApplicationCreateSerializer,
    ApplicationOfferRespondSerializer,
    ApplicationWithdrawSerializer,
    CandidateApplicationDetailSerializer,
    CandidateApplicationHistorySerializer,
    CandidateApplicationListSerializer,
    CandidateApplicationOfferRespondResponseSerializer,
    RevokeCvConsentResponseSerializer,
    RevokeCvConsentSerializer,
)
from apps.applications.services import (
    respond_to_offer,
    revoke_cv_consent,
    submit_application,
    withdraw_application,
)
from apps.applications.state_machine import (
    ApplicationDomainError,
    ApplicationEligibilityError,
    ApplicationPermissionError,
    ApplicationTransitionError,
    DocumentAuthorizationError,
    DuplicateApplicationError,
)
from apps.applications.throttling import (
    ApplicationActionThrottle,
    ApplicationSubmitThrottle,
)
from apps.jobs.models import JobPosting
from apps.storage.models import CandidateDocument


class BoundedApplicationsPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50


def _base_candidate_applications_queryset(user):
    return (
        JobApplication.objects.select_related(
            "job",
            "job__organization",
            "job__category",
            "selected_document",
        )
        .filter(candidate_profile__user=user)
        .order_by("-submitted_at")
    )


def _get_owned_application_detail_or_404(request: Request, application_id: UUID) -> JobApplication:
    qs = _base_candidate_applications_queryset(request.user).prefetch_related(
        Prefetch(
            "status_history",
            queryset=ApplicationStatusHistory.objects.filter(is_candidate_visible=True).order_by("created_at"),
            to_attr="candidate_visible_history",
        ),
        Prefetch(
            "interviews",
            queryset=ApplicationInterview.objects.order_by("scheduled_start", "created_at", "id"),
            to_attr="candidate_visible_interviews",
        ),
        Prefetch(
            "offers",
            queryset=ApplicationOffer.objects.exclude(status=OfferStatus.DRAFT).order_by("-created_at"),
            to_attr="candidate_visible_offers",
        ),
    )
    app = qs.filter(id=application_id).first()
    if app is None:
        raise NotFound("Application not found.")
    return app


def _extract_idempotency_key(request: Request, validated_key: UUID | None) -> UUID | None:
    if validated_key is not None:
        return validated_key
    header_val = (request.headers.get("Idempotency-Key") or "").strip()
    if not header_val:
        return None
    try:
        return UUID(header_val)
    except ValueError as exc:
        raise ApplicationEligibilityError("Idempotency-Key header must be a valid UUID.") from exc


class CandidateApplicationListCreateView(APIView):
    """List authenticated job seeker's applications or submit a new application."""

    permission_classes = [IsJobSeeker, IsEmailVerified]

    def get_throttles(self):
        if self.request and self.request.method == "POST":
            return [ApplicationSubmitThrottle()]
        return []

    @extend_schema(
        summary="List authenticated job seeker's applications",
        parameters=[
            OpenApiParameter(name="status", description="Filter by application status", required=False, type=str),
            OpenApiParameter(name="category", description="Filter by job category slug", required=False, type=str),
            OpenApiParameter(name="submitted_after", description="ISO date/datetime lower bound", required=False, type=str),
            OpenApiParameter(name="submitted_before", description="ISO date/datetime upper bound", required=False, type=str),
        ],
        responses={
            200: CandidateApplicationListSerializer(many=True),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Verified JOB_SEEKER account required."),
        },
        tags=["Applications (Candidate)"],
    )
    def get(self, request: Request) -> Response:
        qs = _base_candidate_applications_queryset(request.user)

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
        return paginator.get_paginated_response(CandidateApplicationListSerializer(page, many=True).data)

    @extend_schema(
        summary="Submit a job application with optional CV and explicit consent",
        request=ApplicationCreateSerializer,
        responses={
            201: CandidateApplicationDetailSerializer,
            200: OpenApiResponse(
                response=CandidateApplicationDetailSerializer,
                description="Idempotent replay returning existing application.",
            ),
            400: OpenApiResponse(description="Validation, eligibility, or CV consent error."),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Verified JOB_SEEKER account required."),
            404: OpenApiResponse(description="Job not found."),
            409: OpenApiResponse(description="Duplicate application for this job."),
            429: OpenApiResponse(description="Submission rate limit exceeded."),
        },
        tags=["Applications (Candidate)"],
    )
    def post(self, request: Request) -> Response:
        serializer = ApplicationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        try:
            idem_key = _extract_idempotency_key(request, validated.get("idempotency_key"))
        except ApplicationEligibilityError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        job = JobPosting.objects.select_related("organization").filter(id=validated["job_id"]).first()
        if job is None:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)

        document: CandidateDocument | None = None
        doc_id = validated.get("document_id")
        if doc_id is not None:
            # Verify document exists; ownership & cleanliness are enforced inside submit_application()
            document = CandidateDocument.objects.filter(id=doc_id).first()
            if document is None:
                return Response(
                    {"detail": "Selected CV document was not found or is not eligible."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Detect idempotent replay before calling submit_application so we can return 200 vs 201
        is_replay = False
        if idem_key is not None:
            is_replay = JobApplication.objects.filter(
                candidate_profile__user=request.user,
                idempotency_key=idem_key,
                job_id=job.id,
            ).exists()

        correlation_id = (request.headers.get("X-Request-ID") or "").strip()[:64]
        try:
            application = submit_application(
                candidate_user=request.user,
                job=job,
                document=document,
                cv_consent_accepted=bool(validated.get("cv_consent_accepted", False)),
                consent_version=str(validated.get("consent_version") or "v1.0"),
                cover_letter=str(validated.get("cover_letter") or ""),
                idempotency_key=idem_key,
                correlation_id=correlation_id,
            )
        except DuplicateApplicationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationEligibilityError, DocumentAuthorizationError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        detailed = _get_owned_application_detail_or_404(request, application.id)
        http_status = status.HTTP_200_OK if is_replay else status.HTTP_201_CREATED
        return Response(CandidateApplicationDetailSerializer(detailed).data, status=http_status)


class CandidateApplicationDetailView(APIView):
    """Retrieve a single application owned by the authenticated job seeker."""

    permission_classes = [IsJobSeeker, IsEmailVerified]

    @extend_schema(
        summary="Retrieve candidate's own application detail",
        responses={
            200: CandidateApplicationDetailSerializer,
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Verified JOB_SEEKER account required."),
            404: OpenApiResponse(description="Application not found."),
        },
        tags=["Applications (Candidate)"],
    )
    def get(self, request: Request, application_id: UUID) -> Response:
        app = _get_owned_application_detail_or_404(request, application_id)
        return Response(CandidateApplicationDetailSerializer(app).data, status=status.HTTP_200_OK)


class CandidateApplicationHistoryView(APIView):
    """Retrieve candidate-safe status history for an application owned by the authenticated seeker."""

    permission_classes = [IsJobSeeker, IsEmailVerified]

    @extend_schema(
        summary="List candidate-visible status history for an owned application",
        responses={
            200: CandidateApplicationHistorySerializer(many=True),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Verified JOB_SEEKER account required."),
            404: OpenApiResponse(description="Application not found."),
        },
        tags=["Applications (Candidate)"],
    )
    def get(self, request: Request, application_id: UUID) -> Response:
        app = (
            JobApplication.objects.filter(
                id=application_id,
                candidate_profile__user=request.user,
            ).first()
        )
        if app is None:
            raise NotFound("Application not found.")
        history = ApplicationStatusHistory.objects.filter(
            application_id=app.id,
            is_candidate_visible=True,
        ).order_by("created_at")
        return Response(
            CandidateApplicationHistorySerializer(history, many=True).data,
            status=status.HTTP_200_OK,
        )


class CandidateApplicationRevokeConsentView(APIView):
    """Revoke employer CV-sharing consent independently without withdrawing the application."""

    permission_classes = [IsJobSeeker, IsEmailVerified]
    throttle_classes = [ApplicationActionThrottle]

    @extend_schema(
        summary="Revoke CV-sharing consent for an owned application",
        request=RevokeCvConsentSerializer,
        responses={
            200: RevokeCvConsentResponseSerializer,
            400: OpenApiResponse(description="No CV consent exists on this application."),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Verified JOB_SEEKER account required."),
            404: OpenApiResponse(description="Application not found."),
            429: OpenApiResponse(description="Action rate limit exceeded."),
        },
        tags=["Applications (Candidate)"],
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        serializer = RevokeCvConsentSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)

        app = (
            JobApplication.objects.select_related("selected_document", "candidate_profile")
            .filter(id=application_id, candidate_profile__user=request.user)
            .first()
        )
        if app is None:
            raise NotFound("Application not found.")

        was_already_revoked = False
        try:
            was_already_revoked = bool(app.selected_document.consent_revoked)
        except ApplicationDocument.DoesNotExist:
            was_already_revoked = False

        correlation_id = (request.headers.get("X-Request-ID") or "").strip()[:64]
        try:
            revoke_cv_consent(
                application=app,
                candidate_user=request.user,
                reason=str(serializer.validated_data.get("reason") or ""),
                correlation_id=correlation_id,
                allow_idempotent=True,
            )
        except DocumentAuthorizationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        app_doc = ApplicationDocument.objects.get(application_id=app.id)
        payload = {
            "application_id": app.id,
            "consent_revoked": app_doc.consent_revoked,
            "consent_revoked_at": app_doc.consent_revoked_at,
            "already_revoked": was_already_revoked,
            "detail": (
                "Future employer CV access authorization has been revoked for this application. "
                "Your application remains active."
            ),
        }
        return Response(RevokeCvConsentResponseSerializer(payload).data, status=status.HTTP_200_OK)


class CandidateApplicationWithdrawView(APIView):
    """Withdraw an owned application (idempotent if already WITHDRAWN)."""

    permission_classes = [IsJobSeeker, IsEmailVerified]
    throttle_classes = [ApplicationActionThrottle]

    @extend_schema(
        summary="Withdraw an owned job application",
        request=ApplicationWithdrawSerializer,
        responses={
            200: CandidateApplicationDetailSerializer,
            400: OpenApiResponse(description="Application is in a terminal state (e.g. REJECTED or HIRED)."),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Verified JOB_SEEKER account required."),
            404: OpenApiResponse(description="Application not found."),
            429: OpenApiResponse(description="Action rate limit exceeded."),
        },
        tags=["Applications (Candidate)"],
    )
    def post(self, request: Request, application_id: UUID) -> Response:
        serializer = ApplicationWithdrawSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)

        app = (
            JobApplication.objects.select_related("candidate_profile")
            .filter(id=application_id, candidate_profile__user=request.user)
            .first()
        )
        if app is None:
            raise NotFound("Application not found.")

        # Idempotent handling for repeated withdrawal requests: do not duplicate history/outbox
        if app.status == ApplicationStatus.WITHDRAWN:
            detailed = _get_owned_application_detail_or_404(request, app.id)
            return Response(CandidateApplicationDetailSerializer(detailed).data, status=status.HTTP_200_OK)

        correlation_id = (request.headers.get("X-Request-ID") or "").strip()[:64]
        try:
            withdraw_application(
                application=app,
                candidate_user=request.user,
                reason=str(serializer.validated_data.get("reason") or ""),
                correlation_id=correlation_id,
            )
        except ApplicationTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        detailed = _get_owned_application_detail_or_404(request, app.id)
        return Response(CandidateApplicationDetailSerializer(detailed).data, status=status.HTTP_200_OK)


class CandidateApplicationOfferRespondView(APIView):
    """Allow the owning verified job seeker to accept or decline an ISSUED employment offer."""

    permission_classes = [IsJobSeeker, IsEmailVerified]
    throttle_classes = [ApplicationActionThrottle]

    @extend_schema(
        summary="Accept or decline an issued formal employment offer",
        request=ApplicationOfferRespondSerializer,
        responses={
            200: CandidateApplicationOfferRespondResponseSerializer,
            400: OpenApiResponse(description="Invalid payload, expired offer, or invalid offer state."),
            401: OpenApiResponse(description="Authentication required."),
            403: OpenApiResponse(description="Verified JOB_SEEKER account and CSRF token required."),
            404: OpenApiResponse(description="Application or offer not found."),
            429: OpenApiResponse(description="Action rate limit exceeded."),
        },
        tags=["Applications (Candidate)"],
    )
    def post(self, request: Request, application_id: UUID, offer_id: UUID) -> Response:
        serializer = ApplicationOfferRespondSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        offer = (
            ApplicationOffer.objects.select_related("application")
            .filter(
                id=offer_id,
                application_id=application_id,
                application__candidate_profile__user=request.user,
            )
            .exclude(status=OfferStatus.DRAFT)
            .first()
        )
        if offer is None:
            raise NotFound("Offer not found.")

        accept = bool(validated["accept"])
        correlation_id = (request.headers.get("X-Request-ID") or "").strip()[:64]
        try:
            updated_offer = respond_to_offer(
                offer=offer,
                candidate_user=request.user,
                accept=accept,
                response_note=str(validated.get("response_note") or ""),
                correlation_id=correlation_id,
            )
        except ApplicationPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (ApplicationTransitionError, ApplicationDomainError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        updated_offer.application.refresh_from_db(fields=["status"])
        payload = {
            "application_id": updated_offer.application_id,
            "application_status": updated_offer.application.status,
            "offer": updated_offer,
            "responded_at": updated_offer.responded_at,
            "detail": (
                "You have accepted the formal employment offer."
                if accept
                else "You have declined the formal employment offer."
            ),
        }
        return Response(
            CandidateApplicationOfferRespondResponseSerializer(payload).data,
            status=status.HTTP_200_OK,
        )

