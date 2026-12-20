"""Superadmin employer moderation URL routes (/api/v1/admin/employers/)."""
from django.urls import path

from .views_admin import (
    AdminEmployerApproveView,
    AdminEmployerDetailView,
    AdminEmployerListView,
    AdminEmployerReinstateView,
    AdminEmployerRejectView,
    AdminEmployerSuspendView,
    AdminEmployerTeamView,
)

urlpatterns = [
    path("", AdminEmployerListView.as_view(), name="admin-employer-list"),
    path("<uuid:org_id>/", AdminEmployerDetailView.as_view(), name="admin-employer-detail"),
    path("<uuid:org_id>/team/", AdminEmployerTeamView.as_view(), name="admin-employer-team"),
    path(
        "<uuid:org_id>/approve/",
        AdminEmployerApproveView.as_view(),
        name="admin-employer-approve",
    ),
    path(
        "<uuid:org_id>/reject/",
        AdminEmployerRejectView.as_view(),
        name="admin-employer-reject",
    ),
    path(
        "<uuid:org_id>/suspend/",
        AdminEmployerSuspendView.as_view(),
        name="admin-employer-suspend",
    ),
    path(
        "<uuid:org_id>/reinstate/",
        AdminEmployerReinstateView.as_view(),
        name="admin-employer-reinstate",
    ),
]

