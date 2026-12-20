"""Public job marketplace URL routes (/api/v1/jobs/)."""
from django.urls import path

from .views import (
    PublicJobCategoryListView,
    PublicJobDetailView,
    PublicJobListView,
    PublicSkillListView,
)

urlpatterns = [
    path("categories/", PublicJobCategoryListView.as_view(), name="public-job-categories"),
    path("skills/", PublicSkillListView.as_view(), name="public-skill-list"),
    path("", PublicJobListView.as_view(), name="public-job-list"),
    path("<slug:slug>/", PublicJobDetailView.as_view(), name="public-job-detail"),
]

