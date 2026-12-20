"""Read-only serializers for public Nepal location endpoints."""
from rest_framework import serializers

from apps.locations.models import District, Municipality, Province


class ProvinceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Province
        fields = ["id", "code", "name", "slug"]
        read_only_fields = fields


class DistrictSerializer(serializers.ModelSerializer):
    province_id = serializers.UUIDField(source="province.id", read_only=True)
    province_name = serializers.CharField(source="province.name", read_only=True)
    province_slug = serializers.CharField(source="province.slug", read_only=True)

    class Meta:
        model = District
        fields = ["id", "name", "slug", "province_id", "province_name", "province_slug"]
        read_only_fields = fields


class MunicipalitySerializer(serializers.ModelSerializer):
    district_id = serializers.UUIDField(source="district.id", read_only=True)
    district_name = serializers.CharField(source="district.name", read_only=True)
    district_slug = serializers.CharField(source="district.slug", read_only=True)
    province_id = serializers.UUIDField(source="district.province.id", read_only=True)

    class Meta:
        model = Municipality
        fields = [
            "id",
            "name",
            "slug",
            "municipality_type",
            "district_id",
            "district_name",
            "district_slug",
            "province_id",
        ]
        read_only_fields = fields

