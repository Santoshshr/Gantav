"""URL routing for authenticated notification preferences API."""
from django.urls import path

from apps.notifications.views import NotificationPreferencesView

urlpatterns = [
    path("preferences/", NotificationPreferencesView.as_view(), name="notification-preferences"),
]

