"""Employer organization profile API views with strict tenant isolation."""
from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEmailVerifiedForWrite, IsEmployer
from apps.employers.models import EmployerMembership, EmployerOrganization
from apps.employers.permissions import CanAccessOrganization
from apps.employers.serializers import (
    EmployerOrganizationSerializer,
    EmployerVerificationResubmitSerializer,
)
from apps.employers.services import (
    EmployerDomainError,
    resubmit_organization_verification,
)
from apps.employers.throttling import EmployerVerificationResubmitThrottle


class EmployerProfileMeView(APIView):
    """Retrieve or update the authenticated employer's active primary organization."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite]

    def _get_membership(self, request: Request) -> EmployerMembership:
        membership = (
            EmployerMembership.objects.select_related("organization")
            .filter(user=request.user, is_active=True)
            .order_by("created_at")
            .first()
        )
        if not membership:
            raise NotFound("No active employer organization membership found.")
        return membership

    @extend_schema(
        summary="Get current employer organization profile",
        responses={200: EmployerOrganizationSerializer},
        tags=["Profiles"],
    )
    def get(self, request: Request) -> Response:
        membership = self._get_membership(request)
        serializer = EmployerOrganizationSerializer(
            membership.organization,
            context={"membership": membership},
        )
        return Response(serializer.data)

    @extend_schema(
        summary="Update current employer organization profile",
        request=EmployerOrganizationSerializer,
        responses={200: EmployerOrganizationSerializer},
        tags=["Profiles"],
    )
    def patch(self, request: Request) -> Response:
        membership = self._get_membership(request)
        if not membership.can_manage_profile:
            raise PermissionDenied("Only organization owners or admins can update the organization profile.")
        serializer = EmployerOrganizationSerializer(
            membership.organization,
            data=request.data,
            partial=True,
            context={"membership": membership},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class EmployerOrganizationDetailView(APIView):
    """Tenant-isolated organization detail endpoint verifying membership by org UUID."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite, CanAccessOrganization]

    def _get_org_and_membership(
        self,
        request: Request,
        org_id: UUID,
    ) -> tuple[EmployerOrganization, EmployerMembership]:
        membership = (
            EmployerMembership.objects.select_related("organization")
            .filter(user=request.user, organization_id=org_id, is_active=True)
            .first()
        )
        if not membership:
            raise PermissionDenied("You do not have access to this organization.")
        org = membership.organization
        self.check_object_permissions(request, org)
        return org, membership

    @extend_schema(
        summary="Get specific employer organization (member only)",
        responses={200: EmployerOrganizationSerializer},
        tags=["Profiles"],
    )
    def get(self, request: Request, org_id: UUID) -> Response:
        org, membership = self._get_org_and_membership(request, org_id)
        return Response(
            EmployerOrganizationSerializer(org, context={"membership": membership}).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        summary="Update specific employer organization (owner/admin only)",
        request=EmployerOrganizationSerializer,
        responses={200: EmployerOrganizationSerializer},
        tags=["Profiles"],
    )
    def patch(self, request: Request, org_id: UUID) -> Response:
        org, membership = self._get_org_and_membership(request, org_id)
        serializer = EmployerOrganizationSerializer(
            org,
            data=request.data,
            partial=True,
            context={"membership": membership},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class EmployerOrganizationResubmitVerificationView(APIView):
    """Allow an organization OWNER/ADMIN to resubmit a REJECTED organization for review."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite, CanAccessOrganization]
    throttle_classes = [EmployerVerificationResubmitThrottle]

    @extend_schema(
        summary="Resubmit a rejected organization for verification review",
        request=EmployerVerificationResubmitSerializer,
        responses={200: EmployerOrganizationSerializer},
        tags=["Profiles"],
    )
    def post(self, request: Request, org_id: UUID) -> Response:
        membership = (
            EmployerMembership.objects.select_related("organization")
            .filter(user=request.user, organization_id=org_id, is_active=True)
            .first()
        )
        if not membership:
            raise PermissionDenied("You do not have access to this organization.")
        self.check_object_permissions(request, membership.organization)

        req_serializer = EmployerVerificationResubmitSerializer(data=request.data or {})
        req_serializer.is_valid(raise_exception=True)

        try:
            updated = resubmit_organization_verification(
                organization_id=membership.organization_id,
                actor=request.user,
                note=req_serializer.validated_data.get("note", ""),
            )
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            EmployerOrganizationSerializer(updated, context={"membership": membership}).data,
            status=status.HTTP_200_OK,
        )


