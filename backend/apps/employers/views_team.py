"""DRF views for employer team membership and invitation management."""
from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEmailVerified, IsEmailVerifiedForWrite, IsEmployer
from apps.employers.models import (
    EmployerInvitation,
    EmployerInvitationStatus,
    EmployerMembership,
    EmployerOrganization,
    MembershipRole,
)
from apps.employers.serializers_team import (
    EmployerInvitationAcceptSerializer,
    EmployerInvitationCreateSerializer,
    EmployerInvitationSerializer,
    TeamMemberRoleUpdateSerializer,
    TeamMemberSerializer,
)
from apps.employers.services import EmployerDomainError, EmployerTransitionError
from apps.employers.services_team import (
    EmployerPermissionError,
    accept_invitation,
    create_invitation,
    leave_organization,
    remove_member,
    resend_invitation,
    revoke_invitation,
    update_member_role,
)
from apps.employers.throttling import (
    EmployerInvitationAcceptThrottle,
    EmployerInvitationCreateThrottle,
    EmployerInvitationResendThrottle,
)


class BoundedTeamPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 50


def _get_active_membership(user, org_id: UUID) -> EmployerMembership | None:
    return (
        EmployerMembership.objects.select_related("organization")
        .filter(user=user, organization_id=org_id, is_active=True)
        .first()
    )


class TeamMemberListView(APIView):
    """List active members of an employer organization (all active members)."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite]

    @extend_schema(
        summary="List active team members for an organization",
        responses={200: TeamMemberSerializer(many=True)},
        tags=["Employers (Team)"],
    )
    def get(self, request: Request, org_id: UUID) -> Response:
        membership = _get_active_membership(request.user, org_id)
        if not membership:
            return Response(
                {"detail": "You do not have permission to access this organization."},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = (
            EmployerMembership.objects.select_related("user")
            .filter(organization_id=org_id, is_active=True)
            .order_by("created_at")
        )
        paginator = BoundedTeamPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(TeamMemberSerializer(page, many=True).data)


class TeamMemberDetailView(APIView):
    """Update a team member's role or soft-deactivate their membership."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite]

    @extend_schema(
        summary="Update a team member's role",
        request=TeamMemberRoleUpdateSerializer,
        responses={200: TeamMemberSerializer},
        tags=["Employers (Team)"],
    )
    def patch(self, request: Request, org_id: UUID, membership_id: UUID) -> Response:
        serializer = TeamMemberRoleUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated = update_member_role(
                organization_id=org_id,
                membership_id=membership_id,
                actor=request.user,
                new_role=serializer.validated_data["role"],
            )
        except EmployerOrganization.DoesNotExist:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerMembership.DoesNotExist:
            return Response({"detail": "Membership not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(TeamMemberSerializer(updated).data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Remove (soft-deactivate) a team member",
        responses={200: TeamMemberSerializer},
        tags=["Employers (Team)"],
    )
    def delete(self, request: Request, org_id: UUID, membership_id: UUID) -> Response:
        try:
            removed = remove_member(
                organization_id=org_id,
                membership_id=membership_id,
                actor=request.user,
            )
        except EmployerOrganization.DoesNotExist:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerMembership.DoesNotExist:
            return Response({"detail": "Membership not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(TeamMemberSerializer(removed).data, status=status.HTTP_200_OK)


class TeamLeaveOrganizationView(APIView):
    """Voluntarily leave an employer organization (last-OWNER protected)."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite]

    @extend_schema(
        summary="Voluntarily leave an employer organization",
        responses={200: TeamMemberSerializer},
        tags=["Employers (Team)"],
    )
    def post(self, request: Request, org_id: UUID) -> Response:
        try:
            left = leave_organization(organization_id=org_id, actor=request.user)
        except EmployerOrganization.DoesNotExist:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(TeamMemberSerializer(left).data, status=status.HTTP_200_OK)


class TeamInvitationListCreateView(APIView):
    """List and create organization team invitations (OWNER/ADMIN only)."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite]

    def get_throttles(self):
        if self.request and self.request.method == "POST":
            return [EmployerInvitationCreateThrottle()]
        return []

    @extend_schema(
        summary="List team invitations for an organization",
        responses={200: EmployerInvitationSerializer(many=True)},
        tags=["Employers (Team)"],
    )
    def get(self, request: Request, org_id: UUID) -> Response:
        membership = _get_active_membership(request.user, org_id)
        if not membership or membership.role not in (MembershipRole.OWNER, MembershipRole.ADMIN):
            return Response(
                {"detail": "Only organization owners and admins can view invitations."},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = (
            EmployerInvitation.objects.select_related("invited_by", "accepted_by")
            .filter(organization_id=org_id)
            .order_by("-created_at")
        )
        status_param = (request.query_params.get("status") or "").strip().upper()
        if status_param and status_param != "ALL":
            if status_param not in EmployerInvitationStatus.values:
                return Response(
                    {"detail": "Invalid status filter."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(status=status_param)

        paginator = BoundedTeamPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(EmployerInvitationSerializer(page, many=True).data)

    @extend_schema(
        summary="Create a new employer team invitation",
        request=EmployerInvitationCreateSerializer,
        responses={201: EmployerInvitationSerializer},
        tags=["Employers (Team)"],
    )
    def post(self, request: Request, org_id: UUID) -> Response:
        serializer = EmployerInvitationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            invitation = create_invitation(
                organization_id=org_id,
                actor=request.user,
                invited_email=serializer.validated_data["email"],
                role=serializer.validated_data["role"],
            )
        except EmployerOrganization.DoesNotExist:
            return Response({"detail": "Organization not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerInvitationSerializer(invitation).data, status=status.HTTP_201_CREATED)


class TeamInvitationResendView(APIView):
    """Rotate token and resend a pending invitation."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite]
    throttle_classes = [EmployerInvitationResendThrottle]

    @extend_schema(
        summary="Resend a pending employer team invitation",
        responses={200: EmployerInvitationSerializer},
        tags=["Employers (Team)"],
    )
    def post(self, request: Request, org_id: UUID, inv_id: UUID) -> Response:
        try:
            invitation = resend_invitation(
                organization_id=org_id,
                invitation_id=inv_id,
                actor=request.user,
            )
        except (EmployerOrganization.DoesNotExist, EmployerInvitation.DoesNotExist):
            return Response({"detail": "Invitation not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(EmployerInvitationSerializer(invitation).data, status=status.HTTP_200_OK)


class TeamInvitationRevokeView(APIView):
    """Revoke a pending invitation immediately."""

    permission_classes = [IsEmployer, IsEmailVerifiedForWrite]

    @extend_schema(
        summary="Revoke a pending employer team invitation",
        responses={200: EmployerInvitationSerializer},
        tags=["Employers (Team)"],
    )
    def post(self, request: Request, org_id: UUID, inv_id: UUID) -> Response:
        try:
            invitation = revoke_invitation(
                organization_id=org_id,
                invitation_id=inv_id,
                actor=request.user,
            )
        except (EmployerOrganization.DoesNotExist, EmployerInvitation.DoesNotExist):
            return Response({"detail": "Invitation not found."}, status=status.HTTP_404_NOT_FOUND)
        except EmployerPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(EmployerInvitationSerializer(invitation).data, status=status.HTTP_200_OK)


class TeamInvitationAcceptView(APIView):
    """Accept an employer team invitation (strict founder-approved policy)."""

    permission_classes = [IsEmployer, IsEmailVerified]
    throttle_classes = [EmployerInvitationAcceptThrottle]

    @extend_schema(
        summary="Accept an employer team invitation",
        request=EmployerInvitationAcceptSerializer,
        responses={200: TeamMemberSerializer},
        tags=["Employers (Team)"],
    )
    def post(self, request: Request) -> Response:
        serializer = EmployerInvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            membership = accept_invitation(
                raw_token=serializer.validated_data["token"],
                actor=request.user,
            )
        except EmployerPermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except EmployerTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except EmployerDomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "organization_id": str(membership.organization_id),
                "membership": TeamMemberSerializer(membership).data,
            },
            status=status.HTTP_200_OK,
        )

