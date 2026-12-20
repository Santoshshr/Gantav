"""Root URL configuration for GANTAV."""
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

from apps.core.views_admin import AdminOverviewView
from apps.employers.views_admin import AdminEmployerAuditLogListView
from apps.notifications.views_webhooks import BrevoWebhookView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/profiles/job-seeker/documents/", include("apps.storage.urls")),
    path("api/v1/profiles/job-seeker/", include("apps.candidates.urls")),
    path("api/v1/profiles/employer/", include("apps.employers.urls")),
    path("api/v1/locations/", include("apps.locations.urls")),
    path("api/v1/jobs/", include("apps.jobs.urls_public")),
    path("api/v1/applications/", include("apps.applications.urls")),
    path("api/v1/notifications/", include("apps.notifications.urls")),
    path("api/v1/webhooks/brevo/", BrevoWebhookView.as_view(), name="brevo-webhook"),
    path("api/v1/employer/jobs/", include("apps.jobs.urls_employer")),
    path("api/v1/employer/", include("apps.applications.urls_employer")),
    path("api/v1/admin/overview/", AdminOverviewView.as_view(), name="admin-overview"),
    path("api/v1/admin/employers/", include("apps.employers.urls_admin")),
    path("api/v1/admin/audit-logs/", AdminEmployerAuditLogListView.as_view(), name="admin-audit-logs"),
    path("api/v1/admin/jobs/", include("apps.jobs.urls_admin")),
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/v1/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/v1/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]

