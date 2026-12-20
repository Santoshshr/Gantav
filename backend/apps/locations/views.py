"""Public read-only Nepal location lookup views."""
from uuid import UUID

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.locations.models import District, Municipality, Province
from apps.locations.serializers import (
    DistrictSerializer,
    MunicipalitySerializer,
    ProvinceSerializer,
)


def _is_valid_uuid(value: str) -> bool:
    try:
        UUID(value)
        return True
    except ValueError:
        return False


class ProvinceListView(APIView):
    """List all Nepal provinces."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="List Nepal provinces",
        responses={200: ProvinceSerializer(many=True)},
        tags=["Locations"],
    )
    def get(self, request: Request) -> Response:
        provinces = Province.objects.all()
        return Response(ProvinceSerializer(provinces, many=True).data, status=status.HTTP_200_OK)


class DistrictListView(APIView):
    """List Nepal districts, optionally filtered by province UUID or slug."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="List Nepal districts",
        parameters=[
            OpenApiParameter(name="province", type=str, required=False, description="Filter by province UUID or slug"),
        ],
        responses={200: DistrictSerializer(many=True)},
        tags=["Locations"],
    )
    def get(self, request: Request) -> Response:
        qs = District.objects.select_related("province").all()
        province_param = (request.query_params.get("province") or "").strip()
        if province_param:
            if _is_valid_uuid(province_param):
                qs = qs.filter(province_id=province_param)
            else:
                qs = qs.filter(province__slug=province_param)
        return Response(DistrictSerializer(qs, many=True).data, status=status.HTTP_200_OK)


class MunicipalityListView(APIView):
    """List Nepal municipalities, optionally filtered by district UUID or slug."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="List Nepal municipalities",
        parameters=[
            OpenApiParameter(name="district", type=str, required=False, description="Filter by district UUID or slug"),
        ],
        responses={200: MunicipalitySerializer(many=True)},
        tags=["Locations"],
    )
    def get(self, request: Request) -> Response:
        qs = Municipality.objects.select_related("district", "district__province").all()
        district_param = (request.query_params.get("district") or "").strip()
        if district_param:
            if _is_valid_uuid(district_param):
                qs = qs.filter(district_id=district_param)
            else:
                qs = qs.filter(district__slug=district_param)
        return Response(MunicipalitySerializer(qs, many=True).data, status=status.HTTP_200_OK)

