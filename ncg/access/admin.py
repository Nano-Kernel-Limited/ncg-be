from django.contrib import admin

from .models import RoleAssignment


@admin.register(RoleAssignment)
class RoleAssignmentAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "scope_node", "granted_by", "revoked_at")
    list_filter = ("role",)
    raw_id_fields = ("user", "scope_node", "granted_by")
    search_fields = ("user__username", "scope_node__name")
