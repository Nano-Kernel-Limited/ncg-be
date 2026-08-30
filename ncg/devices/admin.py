from django.contrib import admin

from .models import Device


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("serial", "classroom", "vendor", "status", "app_version", "last_seen_at")
    list_filter = ("vendor", "status")
    raw_id_fields = ("classroom", "credential")
    search_fields = ("serial", "classroom__name")
