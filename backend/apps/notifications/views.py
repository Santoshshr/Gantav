"""Authenticated current-user-only REST API for notification preferences."""
from __future__ import annotations

from django.db import transaction
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsActiveAccount
from apps.notifications.models import NotificationPreference
from apps.notifications.serializers import (
    NotificationPreferenceSerializer,
    NotificationPreferenceUpdateSerializer,
)
from apps.notifications.throttling import (
    NotificationPreferencesReadThrottle,
    NotificationPreferencesWriteThrottle,
)


def get_or_create_user_preference(*, user: User, for_update: bool = False) -> NotificationPreference:
    """Concurrency-safe retrieval/initialization of `user`'s NotificationPreference.

    Uses INSERT ... ON CONFLICT DO NOTHING so simultaneous first-time GET/PATCH
    requests never raise uncaught IntegrityError or reset existing preferences.
    """
    NotificationPreference.objects.bulk_create(
        [NotificationPreference(user=user)],
        ignore_conflicts=True,
    )
    qs = NotificationPreference.objects.filter(user=user)
    if for_update:
        qs = qs.select_for_update()
    return qs.get()


class NotificationPreferencesView(APIView):
    """Read and update the authenticated user's optional notification email preferences.

    Strictly scoped to `request.user` (even for staff/superusers). Mandatory transactional
    categories (account security, submission receipts, interviews, formal offers) are not
    configurable through this endpoint and remain subject to active email suppression.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsActiveAccount]

    def get_throttles(self):
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return [NotificationPreferencesReadThrottle()]
        return [NotificationPreferencesWriteThrottle()]

    @extend_schema(
        summary="Get current user's notification preferences",
        description=(
            "Returns the authenticated user's optional email notification preferences. "
            "Mandatory transactional notifications (account security, application receipts, "
            "interviews, formal offers) cannot be disabled here. Rate limit: 60/min per user."
        ),
        responses={
            200: NotificationPreferenceSerializer,
            403: OpenApiResponse(description="Authentication required."),
            429: OpenApiResponse(description="Rate limit exceeded (60/min)."),
        },
        tags=["Notifications"],
    )
    def get(self, request: Request) -> Response:
        pref = get_or_create_user_preference(user=request.user)
        return Response(NotificationPreferenceSerializer(pref).data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Update current user's optional notification preferences",
        description=(
            "Partially updates the authenticated user's optional email notification preferences. "
            "Requires Django session authentication and a valid CSRF token. Only strict JSON "
            "booleans for `email_new_applications` and `email_application_updates` are accepted; "
            "unknown fields, strings, integers, null, and empty payloads are rejected. "
            "Rate limit: 20/hour per user."
        ),
        request=NotificationPreferenceUpdateSerializer,
        responses={
            200: NotificationPreferenceSerializer,
            400: OpenApiResponse(description="Validation error (invalid boolean, unknown field, or empty body)."),
            403: OpenApiResponse(description="Authentication or CSRF token required."),
            429: OpenApiResponse(description="Rate limit exceeded (20/hour)."),
        },
        tags=["Notifications"],
    )
    def patch(self, request: Request) -> Response:
        serializer = NotificationPreferenceUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            pref = get_or_create_user_preference(user=request.user, for_update=True)
            update_fields = ["updated_at"]
            for field, value in serializer.validated_data.items():
                setattr(pref, field, value)
                update_fields.append(field)
            pref.save(update_fields=update_fields)

        return Response(NotificationPreferenceSerializer(pref).data, status=status.HTTP_200_OK)

