from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import AppUser, DeviceCredential


@admin.register(AppUser)
class AppUserAdmin(UserAdmin):
    list_display = ("username", "first_name", "last_name", "is_active", "locked_until")
    list_filter = ("is_active", "is_staff")
    search_fields = ("username", "first_name", "last_name", "phone")


@admin.register(DeviceCredential)
class DeviceCredentialAdmin(admin.ModelAdmin):
    list_display = ("fingerprint", "issued_at", "expires_at", "revoked_at")
    search_fields = ("fingerprint",)
