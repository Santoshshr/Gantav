"""Job seeker profile URL routes (/api/v1/profiles/job-seeker/)."""
from django.urls import path

from .views import (
    CandidateEducationDetailView,
    CandidateEducationListCreateView,
    CandidateExperienceDetailView,
    CandidateExperienceListCreateView,
    CandidateSkillDetailView,
    CandidateSkillListCreateView,
    CandidateSkillSuggestionListCreateView,
    JobSeekerProfileMeView,
)

urlpatterns = [
    path("me/", JobSeekerProfileMeView.as_view(), name="job-seeker-profile-me"),
    path("skills/", CandidateSkillListCreateView.as_view(), name="job-seeker-skill-list-create"),
    path("skills/<uuid:item_id>/", CandidateSkillDetailView.as_view(), name="job-seeker-skill-detail"),
    path(
        "skill-suggestions/",
        CandidateSkillSuggestionListCreateView.as_view(),
        name="job-seeker-skill-suggestion-list-create",
    ),
    path("education/", CandidateEducationListCreateView.as_view(), name="job-seeker-education-list-create"),
    path(
        "education/<uuid:item_id>/",
        CandidateEducationDetailView.as_view(),
        name="job-seeker-education-detail",
    ),
    path("experience/", CandidateExperienceListCreateView.as_view(), name="job-seeker-experience-list-create"),
    path(
        "experience/<uuid:item_id>/",
        CandidateExperienceDetailView.as_view(),
        name="job-seeker-experience-detail",
    ),
]
