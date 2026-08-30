from django.contrib import admin

from .models import EdgeRegion, RegionAssignment


@admin.register(EdgeRegion)
class EdgeRegionAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "kind", "active")
    list_filter = ("kind", "active")


@admin.register(RegionAssignment)
class RegionAssignmentAdmin(admin.ModelAdmin):
    list_display = ("org_unit", "region")
    raw_id_fields = ("org_unit",)
