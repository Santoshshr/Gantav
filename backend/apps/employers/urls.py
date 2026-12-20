"""Employer profile URL routes (/api/v1/profiles/employer/)."""
from django.urls import path

from .views import (
    EmployerOrganizationDetailView,
    EmployerOrganizationResubmitVerificationView,
    EmployerProfileMeView,
)
from .views_team import (
    TeamInvitationAcceptView,
    TeamInvitationListCreateView,
    TeamInvitationResendView,
    TeamInvitationRevokeView,
    TeamLeaveOrganizationView,
    TeamMemberDetailView,
    TeamMemberListView,
)

urlpatterns = [
    path("me/", EmployerProfileMeView.as_view(), name="employer-profile-me"),
    path("organizations/<uuid:org_id>/", EmployerOrganizationDetailView.as_view(), name="employer-org-detail"),
    path(
        "organizations/<uuid:org_id>/resubmit-verification/",
        EmployerOrganizationResubmitVerificationView.as_view(),
        name="employer-org-resubmit-verification",
    ),
    path(
        "organizations/<uuid:org_id>/members/",
        TeamMemberListView.as_view(),
        name="employer-org-members",
    ),
    path(
        "organizations/<uuid:org_id>/members/<uuid:membership_id>/",
        TeamMemberDetailView.as_view(),
        name="employer-org-member-detail",
    ),
    path(
        "organizations/<uuid:org_id>/leave/",
        TeamLeaveOrganizationView.as_view(),
        name="employer-org-leave",
    ),
    path(
        "organizations/<uuid:org_id>/invitations/",
        TeamInvitationListCreateView.as_view(),
        name="employer-org-invitations",
    ),
    path(
        "organizations/<uuid:org_id>/invitations/<uuid:inv_id>/resend/",
        TeamInvitationResendView.as_view(),
        name="employer-org-invitation-resend",
    ),
    path(
        "organizations/<uuid:org_id>/invitations/<uuid:inv_id>/revoke/",
        TeamInvitationRevokeView.as_view(),
        name="employer-org-invitation-revoke",
    ),
    path(
        "invitations/accept/",
        TeamInvitationAcceptView.as_view(),
        name="employer-invitation-accept",
    ),
]

