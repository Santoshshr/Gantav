"""Job seeker profile and structured career-history API views (owner-only)."""
from __future__ import annotations

from uuid import UUID

from django.db.models import Prefetch
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEmailVerifiedForWrite, IsJobSeeker
from apps.candidates.models import (
    CandidateEducation,
    CandidateExperience,
    CandidateSkill,
    JobSeekerProfile,
)
from apps.candidates.serializers import (
    CandidateEducationSerializer,
    CandidateEducationWriteSerializer,
    CandidateExperienceSerializer,
    CandidateExperienceWriteSerializer,
    CandidateSkillCreateSerializer,
    CandidateSkillSerializer,
    CandidateSkillUpdateSerializer,
    JobSeekerProfileSerializer,
    SkillSuggestionCreateSerializer,
)
from apps.candidates.services import (
    CandidateConflictError,
    CandidateDomainError,
    CandidateNotFoundError,
    add_candidate_skill,
    create_candidate_education,
    create_candidate_experience,
    delete_candidate_education,
    delete_candidate_experience,
    delete_candidate_skill,
    submit_skill_suggestion,
    update_candidate_education,
    update_candidate_experience,
    update_candidate_skill,
)
from apps.candidates.throttling import (
    CandidateProfileWriteThrottle,
    CandidateSkillSuggestionThrottle,
)
from apps.jobs.models import SkillSuggestion
from apps.jobs.serializers import SkillSuggestionSerializer


def _get_or_create_profile(request: Request, *, prefetch_structured: bool = False) -> JobSeekerProfile:
    qs = JobSeekerProfile.objects.select_related("user")
    if prefetch_structured:
        qs = qs.prefetch_related(
            Prefetch(
                "candidate_skills",
                queryset=CandidateSkill.objects.select_related("skill").order_by("created_at"),
            ),
            "educations",
            "experiences",
        )
    profile = qs.filter(user=request.user).first()
    if profile is not None:
        return profile
    profile, _ = JobSeekerProfile.objects.get_or_create(
        user=request.user,
        defaults={"full_name": request.user.full_name},
    )
    if prefetch_structured:
        return qs.get(pk=profile.pk)
    return JobSeekerProfile.objects.select_related("user").get(pk=profile.pk)


def _handle_domain_error(exc: CandidateDomainError) -> Response:
    if isinstance(exc, CandidateNotFoundError):
        return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
    if isinstance(exc, CandidateConflictError):
        body: dict[str, object] = {"detail": str(exc)}
        body.update(exc.payload)
        return Response(body, status=status.HTTP_409_CONFLICT)
    return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class JobSeekerProfileMeView(APIView):
    """Retrieve or partially update the authenticated job seeker's own profile."""

    permission_classes = [IsJobSeeker, IsEmailVerifiedForWrite]

    def get_throttles(self):
        if self.request.method == "PATCH":
            return [CandidateProfileWriteThrottle()]
        return []

    @extend_schema(
        summary="Get current job seeker profile",
        responses={200: JobSeekerProfileSerializer},
        tags=["Profiles"],
    )
    def get(self, request: Request) -> Response:
        profile = _get_or_create_profile(request, prefetch_structured=True)
        return Response(JobSeekerProfileSerializer(profile).data)

    @extend_schema(
        summary="Update current job seeker profile",
        request=JobSeekerProfileSerializer,
        responses={200: JobSeekerProfileSerializer},
        tags=["Profiles"],
    )
    def patch(self, request: Request) -> Response:
        profile = _get_or_create_profile(request, prefetch_structured=True)
        serializer = JobSeekerProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class CandidateSkillListCreateView(APIView):
    """List or attach candidate-selectable canonical skills on the authenticated profile."""

    permission_classes = [IsJobSeeker, IsEmailVerifiedForWrite]

    def get_throttles(self):
        if self.request.method == "POST":
            return [CandidateProfileWriteThrottle()]
        return []

    @extend_schema(
        summary="List current job seeker skills",
        responses={200: CandidateSkillSerializer(many=True)},
        tags=["Profiles"],
    )
    def get(self, request: Request) -> Response:
        profile = _get_or_create_profile(request)
        items = CandidateSkill.objects.select_related("skill").filter(profile=profile).order_by("created_at")
        return Response(CandidateSkillSerializer(items, many=True).data)

    @extend_schema(
        summary="Attach a candidate-selectable skill",
        request=CandidateSkillCreateSerializer,
        responses={201: CandidateSkillSerializer},
        tags=["Profiles"],
    )
    def post(self, request: Request) -> Response:
        profile = _get_or_create_profile(request)
        serializer = CandidateSkillCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item = add_candidate_skill(
                profile,
                skill_id=serializer.validated_data["skill_id"],
                proficiency=serializer.validated_data.get("proficiency", ""),
                years_experience=serializer.validated_data.get("years_experience"),
            )
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(CandidateSkillSerializer(item).data, status=status.HTTP_201_CREATED)


class CandidateSkillDetailView(APIView):
    """Update proficiency/years or remove an attached skill on the authenticated profile."""

    permission_classes = [IsJobSeeker, IsEmailVerifiedForWrite]
    throttle_classes = [CandidateProfileWriteThrottle]

    @extend_schema(
        summary="Update an attached candidate skill",
        request=CandidateSkillUpdateSerializer,
        responses={200: CandidateSkillSerializer},
        tags=["Profiles"],
    )
    def patch(self, request: Request, item_id: UUID) -> Response:
        profile = _get_or_create_profile(request)
        serializer = CandidateSkillUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            item = update_candidate_skill(profile, item_id=item_id, updates=serializer.validated_data)
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(CandidateSkillSerializer(item).data)

    @extend_schema(
        summary="Remove an attached candidate skill",
        responses={204: None},
        tags=["Profiles"],
    )
    def delete(self, request: Request, item_id: UUID) -> Response:
        profile = _get_or_create_profile(request)
        try:
            delete_candidate_skill(profile, item_id=item_id)
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CandidateSkillSuggestionListCreateView(APIView):
    """List own skill suggestions or submit a new skill suggestion for superadmin review."""

    permission_classes = [IsJobSeeker, IsEmailVerifiedForWrite]

    def get_throttles(self):
        if self.request.method == "POST":
            return [CandidateSkillSuggestionThrottle()]
        return []

    @extend_schema(
        summary="List own skill suggestions",
        responses={200: SkillSuggestionSerializer(many=True)},
        tags=["Profiles"],
    )
    def get(self, request: Request) -> Response:
        items = (
            SkillSuggestion.objects.select_related("approved_skill")
            .filter(submitted_by=request.user)
            .order_by("-created_at")
        )
        return Response(SkillSuggestionSerializer(items, many=True).data)

    @extend_schema(
        summary="Submit a missing skill suggestion for superadmin review",
        request=SkillSuggestionCreateSerializer,
        responses={201: SkillSuggestionSerializer},
        tags=["Profiles"],
    )
    def post(self, request: Request) -> Response:
        profile = _get_or_create_profile(request)
        serializer = SkillSuggestionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            suggestion = submit_skill_suggestion(
                profile,
                proposed_name=serializer.validated_data["proposed_name"],
            )
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(SkillSuggestionSerializer(suggestion).data, status=status.HTTP_201_CREATED)


class CandidateEducationListCreateView(APIView):
    """List or create education records on the authenticated job seeker profile."""

    permission_classes = [IsJobSeeker, IsEmailVerifiedForWrite]

    def get_throttles(self):
        if self.request.method == "POST":
            return [CandidateProfileWriteThrottle()]
        return []

    @extend_schema(
        summary="List current job seeker education records",
        responses={200: CandidateEducationSerializer(many=True)},
        tags=["Profiles"],
    )
    def get(self, request: Request) -> Response:
        profile = _get_or_create_profile(request)
        items = CandidateEducation.objects.filter(profile=profile)
        return Response(CandidateEducationSerializer(items, many=True).data)

    @extend_schema(
        summary="Create an education record",
        request=CandidateEducationWriteSerializer,
        responses={201: CandidateEducationSerializer},
        tags=["Profiles"],
    )
    def post(self, request: Request) -> Response:
        profile = _get_or_create_profile(request)
        serializer = CandidateEducationWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item = create_candidate_education(profile, validated_data=serializer.validated_data)
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(CandidateEducationSerializer(item).data, status=status.HTTP_201_CREATED)


class CandidateEducationDetailView(APIView):
    """Update or delete an owned education record."""

    permission_classes = [IsJobSeeker, IsEmailVerifiedForWrite]
    throttle_classes = [CandidateProfileWriteThrottle]

    @extend_schema(
        summary="Update an education record",
        request=CandidateEducationWriteSerializer,
        responses={200: CandidateEducationSerializer},
        tags=["Profiles"],
    )
    def patch(self, request: Request, item_id: UUID) -> Response:
        profile = _get_or_create_profile(request)
        existing = CandidateEducation.objects.filter(pk=item_id, profile=profile).first()
        if existing is None:
            return Response({"detail": "Education record not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = CandidateEducationWriteSerializer(existing, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            item = update_candidate_education(
                profile,
                item_id=item_id,
                validated_data=serializer.validated_data,
            )
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(CandidateEducationSerializer(item).data)

    @extend_schema(
        summary="Delete an education record",
        responses={204: None},
        tags=["Profiles"],
    )
    def delete(self, request: Request, item_id: UUID) -> Response:
        profile = _get_or_create_profile(request)
        try:
            delete_candidate_education(profile, item_id=item_id)
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CandidateExperienceListCreateView(APIView):
    """List or create experience records on the authenticated job seeker profile."""

    permission_classes = [IsJobSeeker, IsEmailVerifiedForWrite]

    def get_throttles(self):
        if self.request.method == "POST":
            return [CandidateProfileWriteThrottle()]
        return []

    @extend_schema(
        summary="List current job seeker experience records",
        responses={200: CandidateExperienceSerializer(many=True)},
        tags=["Profiles"],
    )
    def get(self, request: Request) -> Response:
        profile = _get_or_create_profile(request)
        items = CandidateExperience.objects.filter(profile=profile)
        return Response(CandidateExperienceSerializer(items, many=True).data)

    @extend_schema(
        summary="Create an experience record",
        request=CandidateExperienceWriteSerializer,
        responses={201: CandidateExperienceSerializer},
        tags=["Profiles"],
    )
    def post(self, request: Request) -> Response:
        profile = _get_or_create_profile(request)
        serializer = CandidateExperienceWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item = create_candidate_experience(profile, validated_data=serializer.validated_data)
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(CandidateExperienceSerializer(item).data, status=status.HTTP_201_CREATED)


class CandidateExperienceDetailView(APIView):
    """Update or delete an owned experience record."""

    permission_classes = [IsJobSeeker, IsEmailVerifiedForWrite]
    throttle_classes = [CandidateProfileWriteThrottle]

    @extend_schema(
        summary="Update an experience record",
        request=CandidateExperienceWriteSerializer,
        responses={200: CandidateExperienceSerializer},
        tags=["Profiles"],
    )
    def patch(self, request: Request, item_id: UUID) -> Response:
        profile = _get_or_create_profile(request)
        existing = CandidateExperience.objects.filter(pk=item_id, profile=profile).first()
        if existing is None:
            return Response({"detail": "Experience record not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = CandidateExperienceWriteSerializer(existing, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            item = update_candidate_experience(
                profile,
                item_id=item_id,
                validated_data=serializer.validated_data,
            )
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(CandidateExperienceSerializer(item).data)

    @extend_schema(
        summary="Delete an experience record",
        responses={204: None},
        tags=["Profiles"],
    )
    def delete(self, request: Request, item_id: UUID) -> Response:
        profile = _get_or_create_profile(request)
        try:
            delete_candidate_experience(profile, item_id=item_id)
        except CandidateDomainError as exc:
            return _handle_domain_error(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)
