from django.contrib import admin

from .models import CaptureEvent, CaptureFrame


@admin.register(CaptureEvent)
class CaptureEventAdmin(admin.ModelAdmin):
    list_display = ("session", "phase", "triggered_at", "expected_frames", "received_frames")
    list_filter = ("phase",)
    raw_id_fields = ("session",)


@admin.register(CaptureFrame)
class CaptureFrameAdmin(admin.ModelAdmin):
    """
    Deliberately no image preview. Viewing a frame is an audited action that
    goes through the review endpoint; the admin shows the number, not the child.
    """

    list_display = (
        "classroom",
        "capture_event",
        "headcount",
        "confidence",
        "review_state",
        "storage_region",
        "purge_after",
        "purged_at",
    )
    list_filter = ("review_state", "storage_region", "method")
    raw_id_fields = ("capture_event", "classroom")
    readonly_fields = ("object_key", "purged_at", "version")
