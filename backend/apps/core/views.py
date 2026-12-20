"""Health check endpoints for GANTAV."""
import logging

import redis
from django.conf import settings
from django.db import connection
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


class HealthLiveView(APIView):
    """Lightweight liveness probe confirming the Django process is running."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="Liveness health check",
        responses={200: OpenApiTypes.OBJECT},
        tags=["Health"],
    )
    def get(self, request: Request) -> Response:
        return Response({"status": "ok", "service": "gantav-backend"}, status=status.HTTP_200_OK)


class HealthReadyView(APIView):
    """Readiness probe verifying PostgreSQL and Redis connectivity."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="Readiness health check (PostgreSQL & Redis)",
        responses={200: OpenApiTypes.OBJECT, 503: OpenApiTypes.OBJECT},
        tags=["Health"],
    )
    def get(self, request: Request) -> Response:
        checks: dict[str, str] = {}
        all_ok = True

        # Check PostgreSQL
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            checks["database"] = "ok"
        except Exception:
            logger.exception("Database readiness check failed")
            checks["database"] = "error"
            all_ok = False

        # Check Redis
        try:
            client = redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
            client.ping()
            checks["redis"] = "ok"
        except Exception:
            logger.exception("Redis readiness check failed")
            checks["redis"] = "error"
            all_ok = False

        http_status = status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return Response(
            {
                "status": "ok" if all_ok else "degraded",
                "service": "gantav-backend",
                "checks": checks,
            },
            status=http_status,
        )

