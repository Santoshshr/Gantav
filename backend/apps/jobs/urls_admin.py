"""Superadmin job moderation URL routes (/api/v1/admin/jobs/)."""
from django.urls import path

from .views import AdminJobApproveView, AdminJobModerationListView, AdminJobRejectView

urlpatterns = [
    path("", AdminJobModerationListView.as_view(), name="admin-job-list"),
    path("<uuid:job_id>/approve/", AdminJobApproveView.as_view(), name="admin-job-approve"),
    path("<uuid:job_id>/reject/", AdminJobRejectView.as_view(), name="admin-job-reject"),
]

