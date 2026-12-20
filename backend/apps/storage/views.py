"""Secure candidate CV management API views (JOB_SEEKER + IsEmailVerified only)."""
from uuid import UUID

from django.http import FileResponse
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEmailVerified, IsJobSeeker
from apps.candidates.models import JobSeekerProfile
from apps.storage.backends import StorageConfigurationError, StorageOperationError
from apps.storage.models import CandidateDocument, DocumentStatus
from apps.storage.serializers import (
    CandidateDocumentSerializer,
    CandidateDocumentUploadSerializer,
)
from apps.storage.services import (
    DocumentAccessError,
    DocumentNotFoundError,
    DocumentQuotaExceededError,
    delete_candidate_cv,
    prepare_cv_download,
    set_primary_cv,
    upload_candidate_cv,
)
from apps.storage.throttling import DocumentDownloadThrottle, DocumentUploadThrottle
from apps.storage.validators import DocumentValidationError


def _get_owned_profile(request: Request) -> JobSeekerProfile:
    profile, _ = JobSeekerProfile.objects.get_or_create(
        user=request.user,
        defaults={"full_name": request.user.full_name},
    )
    return profile


class CandidateDocumentListCreateView(APIView):
    """List current candidate's CVs or upload a new private CV."""

    permission_classes = [IsJobSeeker, IsEmailVerified]
    parser_classes = [MultiPartParser, FormParser]

    def get_throttles(self):
        if self.request and self.request.method == "POST":
            return [DocumentUploadThrottle()]
        return []

    @extend_schema(
        summary="List authenticated job seeker's CVs",
        responses={200: CandidateDocumentSerializer(many=True)},
        tags=["Documents"],
    )
    def get(self, request: Request) -> Response:
        profile = _get_owned_profile(request)
        docs = CandidateDocument.objects.filter(
            candidate_profile=profile,
        ).exclude(status__in=[DocumentStatus.DELETING, DocumentStatus.DELETED])
        return Response(CandidateDocumentSerializer(docs, many=True).data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Upload a private CV (PDF or DOCX, max 5 MB)",
        request=CandidateDocumentUploadSerializer,
        responses={201: CandidateDocumentSerializer},
        tags=["Documents"],
    )
    def post(self, request: Request) -> Response:
        serializer = CandidateDocumentUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = _get_owned_profile(request)

        try:
            doc = upload_candidate_cv(
                candidate_profile=profile,
                uploaded_file=serializer.validated_data["file"],
                replace_document_id=serializer.validated_data.get("replace_document_id"),
            )
        except DocumentValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except DocumentQuotaExceededError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except DocumentNotFoundError:
            return Response({"detail": "Document not found."}, status=status.HTTP_404_NOT_FOUND)
        except (StorageConfigurationError, StorageOperationError):
            return Response(
                {"detail": "Document storage is temporarily unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(CandidateDocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


class CandidateDocumentSetPrimaryView(APIView):
    """Set one of the candidate's ACTIVE CVs as the primary CV."""

    permission_classes = [IsJobSeeker, IsEmailVerified]

    @extend_schema(
        summary="Set a CV as the candidate's primary CV",
        request=None,
        responses={200: CandidateDocumentSerializer},
        tags=["Documents"],
    )
    def post(self, request: Request, doc_id: UUID) -> Response:
        profile = _get_owned_profile(request)
        try:
            doc = set_primary_cv(candidate_profile=profile, document_id=doc_id)
        except DocumentNotFoundError:
            return Response({"detail": "Document not found."}, status=status.HTTP_404_NOT_FOUND)
        except DocumentAccessError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(CandidateDocumentSerializer(doc).data, status=status.HTTP_200_OK)


class CandidateDocumentDownloadView(APIView):
    """Authorize and deliver either a short-lived signed R2 URL or a private local stream."""

    permission_classes = [IsJobSeeker, IsEmailVerified]
    throttle_classes = [DocumentDownloadThrottle]

    @extend_schema(
        summary="Download an eligible private CV",
        responses={200: OpenApiTypes.OBJECT},
        tags=["Documents"],
    )
    def get(self, request: Request, doc_id: UUID) -> Response | FileResponse:
        profile = _get_owned_profile(request)
        try:
            artifact = prepare_cv_download(candidate_profile=profile, document_id=doc_id)
        except DocumentNotFoundError:
            return Response({"detail": "Document not found."}, status=status.HTTP_404_NOT_FOUND)
        except DocumentAccessError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except (StorageConfigurationError, StorageOperationError):
            return Response(
                {"detail": "Document storage is temporarily unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if artifact.signed_url is not None:
            response = Response(
                {
                    "download_url": artifact.signed_url,
                    "expires_in": artifact.expires_in,
                    "filename": artifact.document.original_filename,
                    "mime_type": artifact.document.mime_type,
                },
                status=status.HTTP_200_OK,
            )
            response["Cache-Control"] = "private, no-store"
            response["X-Content-Type-Options"] = "nosniff"
            return response

        file_response = FileResponse(
            artifact.stream,
            as_attachment=True,
            filename=artifact.document.original_filename,
            content_type=artifact.document.mime_type,
        )
        file_response["Cache-Control"] = "private, no-store"
        file_response["X-Content-Type-Options"] = "nosniff"
        return file_response


class CandidateDocumentDeleteView(APIView):
    """Initiate reliable deletion of one of the candidate's CVs."""

    permission_classes = [IsJobSeeker, IsEmailVerified]

    @extend_schema(
        summary="Delete a candidate CV",
        responses={204: None},
        tags=["Documents"],
    )
    def delete(self, request: Request, doc_id: UUID) -> Response:
        profile = _get_owned_profile(request)
        try:
            delete_candidate_cv(candidate_profile=profile, document_id=doc_id)
        except DocumentNotFoundError:
            return Response({"detail": "Document not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)

