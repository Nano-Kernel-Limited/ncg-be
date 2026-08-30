from django.contrib import admin

from .models import Session, SessionAudience, SessionInvitation


class SessionAudienceInline(admin.TabularInline):
    model = SessionAudience
    raw_id_fields = ("scope_node",)
    extra = 1


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ("title", "teacher", "subject", "grade", "scheduled_start", "state")
    list_filter = ("state", "grade")
    raw_id_fields = ("teacher", "subject")
    date_hierarchy = "scheduled_start"
    inlines = [SessionAudienceInline]


@admin.register(SessionInvitation)
class SessionInvitationAdmin(admin.ModelAdmin):
    list_display = ("session", "classroom", "joined_at", "left_at")
    raw_id_fields = ("session", "classroom")
