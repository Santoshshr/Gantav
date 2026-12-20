"""Candidate document URL routes (/api/v1/profiles/job-seeker/documents/)."""
from django.urls import path

from .views import (
    CandidateDocumentDeleteView,
    CandidateDocumentDownloadView,
    CandidateDocumentListCreateView,
    CandidateDocumentSetPrimaryView,
)

urlpatterns = [
    path("", CandidateDocumentListCreateView.as_view(), name="candidate-document-list-create"),
    path("<uuid:doc_id>/", CandidateDocumentDeleteView.as_view(), name="candidate-document-delete"),
    path("<uuid:doc_id>/set-primary/", CandidateDocumentSetPrimaryView.as_view(), name="candidate-document-set-primary"),
    path("<uuid:doc_id>/download/", CandidateDocumentDownloadView.as_view(), name="candidate-document-download"),
]

