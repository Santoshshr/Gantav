"""Foundation tests for GANTAV core health and OpenAPI schema endpoints."""
from unittest.mock import patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient


@pytest.mark.django_db
def test_health_live_endpoint() -> None:
    client = APIClient()
    response = client.get(reverse("health-live"))
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.django_db
def test_health_ready_endpoint_success() -> None:
    client = APIClient()
    with patch("apps.core.views.redis.from_url") as mock_redis:
        mock_redis.return_value.ping.return_value = True
        response = client.get(reverse("health-ready"))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["redis"] == "ok"


@pytest.mark.django_db
def test_openapi_schema_endpoint() -> None:
    client = APIClient()
    response = client.get(reverse("schema"))
    assert response.status_code == 200
    assert "GANTAV API" in response.content.decode("utf-8")


@pytest.mark.django_db
def test_production_openapi_docs_restricted_to_superadmin() -> None:
    """Phase 6.8.2.1 (FINDING-682-02): Production OpenAPI schema & docs require IsSuperAdmin."""
    from django.utils.module_loading import import_string
    from drf_spectacular.views import (
        SpectacularAPIView,
        SpectacularRedocView,
        SpectacularSwaggerView,
    )

    from apps.accounts.models import AccountStatus, User, UserRole
    from apps.accounts.permissions import IsSuperAdmin
    from config.settings import production as prod_settings

    # Verify production settings restrict drf-spectacular permissions
    assert prod_settings.SPECTACULAR_SETTINGS["SERVE_PERMISSIONS"] == [
        "apps.accounts.permissions.IsSuperAdmin"
    ]
    assert prod_settings.SPECTACULAR_SETTINGS["SERVE_PUBLIC"] is False
    perm_classes = [import_string(p) for p in prod_settings.SPECTACULAR_SETTINGS["SERVE_PERMISSIONS"]]
    assert perm_classes == [IsSuperAdmin]

    seeker = User.objects.create_user(
        email="docs-seeker@example.com",
        password="StrongPassword!123",
        full_name="Seeker",
        role=UserRole.JOB_SEEKER,
        is_email_verified=True,
        account_status=AccountStatus.ACTIVE,
    )
    employer = User.objects.create_user(
        email="docs-employer@example.com",
        password="StrongPassword!123",
        full_name="Employer",
        role=UserRole.EMPLOYER,
        is_email_verified=True,
        account_status=AccountStatus.ACTIVE,
    )
    superadmin = User.objects.create_superuser(
        email="docs-admin@gantav.com",
        password="StrongPassword!123",
        full_name="Admin",
    )

    from rest_framework.test import APIRequestFactory, force_authenticate

    factory = APIRequestFactory()
    views_and_paths = [
        (SpectacularAPIView.as_view(permission_classes=perm_classes), "/api/v1/schema/"),
        (SpectacularAPIView.as_view(permission_classes=perm_classes), "/api/v1/schema/?format=json"),
        (SpectacularSwaggerView.as_view(url_name="schema", permission_classes=perm_classes), "/api/v1/docs/"),
        (SpectacularRedocView.as_view(url_name="schema", permission_classes=perm_classes), "/api/v1/redoc/"),
    ]

    for view_fn, path in views_and_paths:
        # Unauthenticated denied (403 with SessionAuthentication)
        req = factory.get(path)
        assert view_fn(req).status_code == 403

        # Job seeker denied
        req = factory.get(path)
        force_authenticate(req, user=seeker)
        assert view_fn(req).status_code == 403

        # Employer denied
        req = factory.get(path)
        force_authenticate(req, user=employer)
        assert view_fn(req).status_code == 403

        # Superadmin allowed
        req = factory.get(path)
        force_authenticate(req, user=superadmin)
        assert view_fn(req).status_code == 200

