"""Employer recruitment URL routes (/api/v1/employer/)."""
from django.urls import path

from .views_employer import (
    EmployerApplicationCvDownloadView,
    EmployerApplicationDetailView,
    EmployerApplicationInterviewsView,
    EmployerApplicationListView,
    EmployerApplicationNotesView,
    EmployerApplicationOffersView,
    EmployerApplicationTransitionView,
    EmployerInterviewCancelView,
    EmployerInterviewUpdateView,
    EmployerOfferIssueView,
    EmployerOfferWithdrawView,
)

urlpatterns = [
    path("applications/", EmployerApplicationListView.as_view(), name="employer-application-list"),
    path(
        "applications/<uuid:application_id>/",
        EmployerApplicationDetailView.as_view(),
        name="employer-application-detail",
    ),
    path(
        "applications/<uuid:application_id>/transition/",
        EmployerApplicationTransitionView.as_view(),
        name="employer-application-transition",
    ),
    path(
        "applications/<uuid:application_id>/notes/",
        EmployerApplicationNotesView.as_view(),
        name="employer-application-notes",
    ),
    path(
        "applications/<uuid:application_id>/interviews/",
        EmployerApplicationInterviewsView.as_view(),
        name="employer-application-interviews",
    ),
    path(
        "applications/<uuid:application_id>/offers/",
        EmployerApplicationOffersView.as_view(),
        name="employer-application-offers",
    ),
    path(
        "applications/<uuid:application_id>/cv-download/",
        EmployerApplicationCvDownloadView.as_view(),
        name="employer-application-cv-download",
    ),
    path(
        "interviews/<uuid:interview_id>/",
        EmployerInterviewUpdateView.as_view(),
        name="employer-interview-update",
    ),
    path(
        "interviews/<uuid:interview_id>/cancel/",
        EmployerInterviewCancelView.as_view(),
        name="employer-interview-cancel",
    ),
    path(
        "offers/<uuid:offer_id>/issue/",
        EmployerOfferIssueView.as_view(),
        name="employer-offer-issue",
    ),
    path(
        "offers/<uuid:offer_id>/withdraw/",
        EmployerOfferWithdrawView.as_view(),
        name="employer-offer-withdraw",
    ),
]

