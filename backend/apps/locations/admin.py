from django.contrib import admin

from .models import District, Municipality, Province


@admin.register(Province)
class ProvinceAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "slug")
    search_fields = ("name", "slug")
    ordering = ("code",)


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ("name", "province", "slug")
    list_filter = ("province",)
    search_fields = ("name", "slug")


@admin.register(Municipality)
class MunicipalityAdmin(admin.ModelAdmin):
    list_display = ("name", "municipality_type", "district", "slug")
    list_filter = ("municipality_type", "district__province")
    search_fields = ("name", "district__name", "slug")

