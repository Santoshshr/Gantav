"""Public location URL routes (/api/v1/locations/)."""
from django.urls import path

from .views import DistrictListView, MunicipalityListView, ProvinceListView

urlpatterns = [
    path("provinces/", ProvinceListView.as_view(), name="locations-provinces"),
    path("districts/", DistrictListView.as_view(), name="locations-districts"),
    path("municipalities/", MunicipalityListView.as_view(), name="locations-municipalities"),
]

