"""Candidate application URL routes (/api/v1/applications/)."""
from django.urls import path

from .views import (
    CandidateApplicationDetailView,
    CandidateApplicationHistoryView,
    CandidateApplicationListCreateView,
    CandidateApplicationOfferRespondView,
    CandidateApplicationRevokeConsentView,
    CandidateApplicationWithdrawView,
)

urlpatterns = [
    path("", CandidateApplicationListCreateView.as_view(), name="candidate-application-list-create"),
    path("<uuid:application_id>/", CandidateApplicationDetailView.as_view(), name="candidate-application-detail"),
    path(
        "<uuid:application_id>/history/",
        CandidateApplicationHistoryView.as_view(),
        name="candidate-application-history",
    ),
    path(
        "<uuid:application_id>/revoke-cv-consent/",
        CandidateApplicationRevokeConsentView.as_view(),
        name="candidate-application-revoke-cv-consent",
    ),
    path(
        "<uuid:application_id>/withdraw/",
        CandidateApplicationWithdrawView.as_view(),
        name="candidate-application-withdraw",
    ),
    path(
        "<uuid:application_id>/offers/<uuid:offer_id>/respond/",
        CandidateApplicationOfferRespondView.as_view(),
        name="candidate-application-offer-respond",
    ),
]

