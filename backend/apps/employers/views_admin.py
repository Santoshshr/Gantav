"""Superadmin-only DRF views for employer moderation and append-only audit history."""
from uuid import UUID

from django.db.models import Prefetch, Q
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSuperAdmin
from apps.employers.models import (
    EmployerOrganization,
    EmployerOrganizationAuditLog,
    OrganizationAuditAction,
    OrganizationVerificationStatus,
)
from apps.employers.serializers_admin import (
    AdminEmployerAuditLogSerializer,
    AdminEmployerOrganizationDetailSerializer,
    AdminEmployerOrganizationListSerializer,
    AdminModerationOptionalReasonSerializer,
    AdminModerationRequiredReasonSerializer,
)
from apps.employers.services import (
    EmployerDomainError,
    EmployerTransitionError,
    approve_organization,
    reinstate_organization,
    reject_organization,
    suspend_organization,
)


class BoundedAdminPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50


def _get_org_detail_response(org_id: UUID) -> Response:
    recent_audit_prefetch = Prefetch(
        "audit_logs",
        queryset=EmployerOrganizationAuditLog.objects.select_related(
            "organization", "actor"
        ).order_by("-created_at")[:25],
        to_attr="prefetched_recent_audit_logs",
    )
    org = (
        EmployerOrganization.objects.select_related("verified_by")
        .prefetch_related(recent_audit_prefetch)
        .filter(id=org_id)
        .first()
    )
    if not org:
        return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
    return Response(AdminEmployerOrganizationDetailSerializer(org).data, status=status.HTTP_200_OK)


class AdminEmployerListView(APIView):
    """Paginated, filterable list of employer organizations for Superadmin review."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="List employer organizations for superadmin moderation",
        responses={200: AdminEmployerOrganizationListSerializer(many=True)},
        tags=["Employers (Admin)"],
    )
    def get(self, request: Request) -> Response:
        qs = EmployerOrganization.objects.select_related("verified_by").order_by("-created_at")

        status_param = (request.query_params.get("verification_status") or "").strip().upper()
        if status_param and status_param != "ALL":
            if status_param not in OrganizationVerificationStatus.values:
                return Response(
                    {"detail": "Invalid verification_status filter."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(verification_status=status_param)

        query = (request.query_params.get("q") or "").strip()[:120]
        if query:
            qs = qs.filter(
                Q(name__icontains=query)
                | Q(legal_name__icontains=query)
                | Q(registration_number__icontains=query)
                | Q(headquarters_location__icontains=query)
            )

        paginator = BoundedAdminPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = AdminEmployerOrganizationListSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class AdminEmployerDetailView(APIView):
    """Superadmin detail view for a single employer organization and its audit trail."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Retrieve employer organization detail for superadmin moderation",
        responses={200: AdminEmployerOrganizationDetailSerializer},
        tags=["Employers (Admin)"],
    )
    def get(self, request: Request, org_id: UUID) -> Response:
        return _get_org_detail_response(org_id)


class AdminEmployerApproveView(APIView):
    """Approve a PENDING or REJECTED organization via centralized domain service."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Approve an employer organization",
        request=AdminModerationOptionalReasonSerializer,
        responses={200: AdminEmployerOrganizationDetailSerializer},
        tags=["Employers (Admin)"],
    )
    def post(self, request: Request, org_id: UUID) -> Response:
        serializer = AdminModerationOptionalReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            approve_organization(
                organization_id=org_id,
                actor=request.user,
                reason=serializer.validated_data.get("reason", ""),
            )
        except EmployerOrganization.DoesNotExist:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return _get_org_detail_response(org_id)


class AdminEmployerRejectView(APIView):
    """Reject a PENDING organization with mandatory reason."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Reject an employer organization",
        request=AdminModerationRequiredReasonSerializer,
        responses={200: AdminEmployerOrganizationDetailSerializer},
        tags=["Employers (Admin)"],
    )
    def post(self, request: Request, org_id: UUID) -> Response:
        serializer = AdminModerationRequiredReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            reject_organization(
                organization_id=org_id,
                actor=request.user,
                reason=serializer.validated_data["reason"],
            )
        except EmployerOrganization.DoesNotExist:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return _get_org_detail_response(org_id)


class AdminEmployerSuspendView(APIView):
    """Suspend an active organization with mandatory reason."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Suspend an employer organization",
        request=AdminModerationRequiredReasonSerializer,
        responses={200: AdminEmployerOrganizationDetailSerializer},
        tags=["Employers (Admin)"],
    )
    def post(self, request: Request, org_id: UUID) -> Response:
        serializer = AdminModerationRequiredReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            suspend_organization(
                organization_id=org_id,
                actor=request.user,
                reason=serializer.validated_data["reason"],
            )
        except EmployerOrganization.DoesNotExist:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return _get_org_detail_response(org_id)


class AdminEmployerReinstateView(APIView):
    """Reinstate a SUSPENDED organization to its pre-suspension status."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Reinstate a suspended employer organization",
        request=AdminModerationOptionalReasonSerializer,
        responses={200: AdminEmployerOrganizationDetailSerializer},
        tags=["Employers (Admin)"],
    )
    def post(self, request: Request, org_id: UUID) -> Response:
        serializer = AdminModerationOptionalReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            reinstate_organization(
                organization_id=org_id,
                actor=request.user,
                reason=serializer.validated_data.get("reason", ""),
            )
        except EmployerOrganization.DoesNotExist:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return _get_org_detail_response(org_id)


class AdminEmployerAuditLogListView(APIView):
    """Read-only, paginated employer organization moderation audit history."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="List employer organization moderation audit logs (read-only)",
        responses={200: AdminEmployerAuditLogSerializer(many=True)},
        tags=["Audit Logs (Admin)"],
    )
    def get(self, request: Request) -> Response:
        qs = EmployerOrganizationAuditLog.objects.select_related(
            "organization", "actor"
        ).order_by("-created_at")

        action_param = (request.query_params.get("action") or "").strip().upper()
        if action_param and action_param != "ALL":
            if action_param not in OrganizationAuditAction.values:
                return Response(
                    {"detail": "Invalid action filter."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(action=action_param)

        org_id_param = (request.query_params.get("organization_id") or "").strip()
        if org_id_param:
            try:
                parsed_org_id = UUID(org_id_param)
            except ValueError:
                return Response(
                    {"detail": "Invalid organization_id filter."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(organization_id=parsed_org_id)

        paginator = BoundedAdminPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = AdminEmployerAuditLogSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)




class AdminEmployerTeamView(APIView):
    """Superadmin read-only team members, invitations, and membership audit view."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(
        summary="Inspect employer organization team, invitations, and membership audit (read-only)",
        tags=["Employers (Admin)"],
    )
    def get(self, request: Request, org_id: UUID) -> Response:
        from apps.employers.models import EmployerInvitation, EmployerMembership, EmployerMembershipAuditLog
        from apps.employers.serializers_team import (
            EmployerInvitationSerializer,
            EmployerMembershipAuditLogSerializer,
            TeamMemberSerializer,
        )

        org = EmployerOrganization.objects.filter(id=org_id).first()
        if not org:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)

        members = list(
            EmployerMembership.objects.select_related("user")
            .filter(organization=org, is_active=True)
            .order_by("created_at")[:50]
        )
        invitations = list(
            EmployerInvitation.objects.select_related("invited_by", "accepted_by")
            .filter(organization=org)
            .order_by("-created_at")[:50]
        )
        audit_logs = list(
            EmployerMembershipAuditLog.objects.select_related("actor")
            .filter(organization=org)
            .order_by("-created_at")[:25]
        )
        return Response(
            {
                "organization_id": str(org.id),
                "members": TeamMemberSerializer(members, many=True).data,
                "invitations": EmployerInvitationSerializer(invitations, many=True).data,
                "membership_audit_logs": EmployerMembershipAuditLogSerializer(
                    audit_logs, many=True
                ).data,
            },
            status=status.HTTP_200_OK,
        )
