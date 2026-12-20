"""Employer profile URL routes (/api/v1/profiles/employer/)."""
from django.urls import path

from .views import (
    EmployerOrganizationDetailView,
    EmployerOrganizationResubmitVerificationView,
    EmployerProfileMeView,
)

urlpatterns = [
    path("me/", EmployerProfileMeView.as_view(), name="employer-profile-me"),
    path("organizations/<uuid:org_id>/", EmployerOrganizationDetailView.as_view(), name="employer-org-detail"),
    path(
        "organizations/<uuid:org_id>/resubmit-verification/",
        EmployerOrganizationResubmitVerificationView.as_view(),
        name="employer-org-resubmit-verification",
    ),
]

