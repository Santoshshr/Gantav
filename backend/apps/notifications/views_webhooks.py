"""Authenticated Brevo transactional email webhook ingestion endpoint."""
from __future__ import annotations

import hmac
import ipaddress
import json
import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.notifications.throttling import BrevoWebhookThrottle
from apps.notifications.webhooks import ingest_brevo_webhook_payload

logger = logging.getLogger(__name__)

MAX_BREVO_WEBHOOK_BODY_BYTES = 64 * 1024  # 64 KB


def _is_client_ip_allowed(request: Request) -> bool:
    """Enforce optional BREVO_WEBHOOK_ALLOWED_CIDRS when configured.

    Uses DRF's throttle `get_ident()` so `REST_FRAMEWORK['NUM_PROXIES']` is honored
    consistently and spoofed X-Forwarded-For headers are ignored when NUM_PROXIES=0.
    """
    allowed_cidrs = getattr(settings, "BREVO_WEBHOOK_ALLOWED_CIDRS", []) or []
    cleaned_cidrs = [str(cidr).strip() for cidr in allowed_cidrs if str(cidr).strip()]
    if not cleaned_cidrs:
        return True

    client_ip_str = BrevoWebhookThrottle().get_ident(request)
    if not client_ip_str:
        return False

    try:
        client_ip = ipaddress.ip_address(client_ip_str)
    except ValueError:
        return False

    for cidr in cleaned_cidrs:
        try:
            network = ipaddress.ip_network(cidr, strict=False)
        except ValueError:
            logger.warning("Ignoring invalid CIDR in BREVO_WEBHOOK_ALLOWED_CIDRS configuration.")
            continue
        if client_ip in network:
            return True
    return False


def _authenticate_bearer_token(request: Request) -> bool:
    """Fail-closed, constant-time Bearer token verification against BREVO_WEBHOOK_SECRET."""
    expected_secret = (getattr(settings, "BREVO_WEBHOOK_SECRET", "") or "").strip()
    if not expected_secret:
        logger.warning("Brevo webhook rejected: BREVO_WEBHOOK_SECRET is not configured.")
        return False

    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    if not isinstance(auth_header, str) or not auth_header:
        return False

    parts = auth_header.split(" ")
    if len(parts) != 2 or parts[0] != "Bearer" or not parts[1]:
        return False

    return hmac.compare_digest(parts[1].encode("utf-8"), expected_secret.encode("utf-8"))


class BrevoWebhookView(APIView):
    """Receive and durably enqueue authenticated Brevo transactional delivery events.

    Session authentication is explicitly disabled so browser sessions cannot bypass
    Bearer token verification. Raw payloads, headers, and emails are never logged or stored.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [BrevoWebhookThrottle]

    @extend_schema(
        summary="Receive Brevo transactional email webhook",
        description=(
            "Authenticated provider webhook endpoint for Brevo transactional delivery events. "
            "Requires `Authorization: Bearer <BREVO_WEBHOOK_SECRET>`."
        ),
        request=inline_serializer(
            name="BrevoWebhookPayload",
            fields={
                "event": serializers.CharField(),
                "email": serializers.EmailField(required=False),
                "message-id": serializers.CharField(required=False),
                "ts_event": serializers.IntegerField(required=False),
                "reason": serializers.CharField(required=False),
            },
        ),
        responses={
            200: inline_serializer(
                name="BrevoWebhookAckResponse",
                fields={"status": serializers.ChoiceField(choices=["accepted", "duplicate", "ignored"])},
            ),
            400: OpenApiResponse(description="Invalid JSON or webhook event payload."),
            401: OpenApiResponse(description="Missing, invalid, or unconfigured Bearer token."),
            403: OpenApiResponse(description="Client IP not in configured allowlist."),
            413: OpenApiResponse(description="Payload exceeds 64 KB limit."),
            415: OpenApiResponse(description="Content-Type must be application/json."),
            429: OpenApiResponse(description="Rate limit exceeded."),
            503: OpenApiResponse(description="Database unavailable; provider should retry."),
        },
        tags=["Webhooks"],
    )
    def post(self, request: Request) -> Response:
        if not _is_client_ip_allowed(request):
            return Response(
                {"detail": "Forbidden."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not _authenticate_bearer_token(request):
            return Response(
                {"detail": "Unauthorized."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        raw_content_length = request.META.get("CONTENT_LENGTH")
        if raw_content_length:
            try:
                if int(raw_content_length) > MAX_BREVO_WEBHOOK_BODY_BYTES:
                    return Response(
                        {"detail": "Payload too large."},
                        status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    )
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid Content-Length header."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        content_type = (request.content_type or "").split(";")[0].strip().lower()
        if content_type != "application/json":
            return Response(
                {"detail": "Unsupported media type. Expected application/json."},
                status=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            )

        raw_body = request.body or b""
        if len(raw_body) > MAX_BREVO_WEBHOOK_BODY_BYTES:
            return Response(
                {"detail": "Payload too large."},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return Response(
                {"detail": "Invalid JSON payload."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(payload, dict):
            return Response(
                {"detail": "Webhook payload must be a JSON object."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            outcome, _event = ingest_brevo_webhook_payload(payload)
        except ValidationError as exc:
            message = exc.messages[0] if getattr(exc, "messages", None) else "Invalid webhook payload."
            return Response(
                {"detail": message},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except DatabaseError:
            logger.exception("Database error while persisting Brevo webhook event.")
            return Response(
                {"detail": "Service temporarily unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response({"status": outcome}, status=status.HTTP_200_OK)

