from django.contrib import admin

from .models import OrgUnit, SchoolProfile


@admin.register(OrgUnit)
class OrgUnitAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "code", "parent", "active")
    list_filter = ("kind", "active")
    search_fields = ("name", "code")
    raw_id_fields = ("parent",)
    readonly_fields = ("path", "depth")


@admin.register(SchoolProfile)
class SchoolProfileAdmin(admin.ModelAdmin):
    list_display = ("org_unit", "management_type", "medium_of_instruction")
    raw_id_fields = ("org_unit",)
    search_fields = ("org_unit__name", "org_unit__code")
