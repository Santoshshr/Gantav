"""Normalized Nepal administrative location models (Province -> District -> Municipality)."""
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class MunicipalityType(models.TextChoices):
    METROPOLITAN = "METROPOLITAN", "Metropolitan City"
    SUB_METROPOLITAN = "SUB_METROPOLITAN", "Sub-Metropolitan City"
    MUNICIPALITY = "MUNICIPALITY", "Municipality"
    RURAL_MUNICIPALITY = "RURAL_MUNICIPALITY", "Rural Municipality"


class Province(TimeStampedUUIDModel):
    """One of Nepal's 7 provinces."""

    code = models.PositiveSmallIntegerField(unique=True)
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True)

    class Meta:
        db_table = "locations_province"
        ordering = ["code"]

    def __str__(self) -> str:
        return self.name


class District(TimeStampedUUIDModel):
    """One of Nepal's 77 districts belonging to a Province."""

    province = models.ForeignKey(
        Province,
        on_delete=models.PROTECT,
        related_name="districts",
    )
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True)

    class Meta:
        db_table = "locations_district"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["province", "name"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.province.name})"


class Municipality(TimeStampedUUIDModel):
    """Local level (Metropolis, Sub-Metropolis, Municipality, or Rural Municipality) within a District."""

    district = models.ForeignKey(
        District,
        on_delete=models.PROTECT,
        related_name="municipalities",
    )
    name = models.CharField(max_length=140)
    municipality_type = models.CharField(
        max_length=32,
        choices=MunicipalityType.choices,
        default=MunicipalityType.MUNICIPALITY,
        db_index=True,
    )
    slug = models.SlugField(max_length=160)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    class Meta:
        db_table = "locations_municipality"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["district", "slug"],
                name="unique_municipality_slug_per_district",
            ),
        ]
        indexes = [
            models.Index(fields=["district", "municipality_type"]),
        ]

    def __str__(self) -> str:
        return f"{self.name}, {self.district.name}"

