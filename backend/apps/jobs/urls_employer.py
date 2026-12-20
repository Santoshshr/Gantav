"""Employer job management URL routes (/api/v1/employer/jobs/)."""
from django.urls import path

from .views import (
    EmployerJobArchiveView,
    EmployerJobCloseView,
    EmployerJobDetailView,
    EmployerJobDuplicateView,
    EmployerJobListCreateView,
    EmployerJobPauseView,
    EmployerJobReopenView,
    EmployerJobSubmitView,
)

urlpatterns = [
    path("", EmployerJobListCreateView.as_view(), name="employer-job-list-create"),
    path("<uuid:job_id>/", EmployerJobDetailView.as_view(), name="employer-job-detail"),
    path("<uuid:job_id>/submit/", EmployerJobSubmitView.as_view(), name="employer-job-submit"),
    path("<uuid:job_id>/pause/", EmployerJobPauseView.as_view(), name="employer-job-pause"),
    path("<uuid:job_id>/reopen/", EmployerJobReopenView.as_view(), name="employer-job-reopen"),
    path("<uuid:job_id>/close/", EmployerJobCloseView.as_view(), name="employer-job-close"),
    path("<uuid:job_id>/archive/", EmployerJobArchiveView.as_view(), name="employer-job-archive"),
    path("<uuid:job_id>/duplicate/", EmployerJobDuplicateView.as_view(), name="employer-job-duplicate"),
]

