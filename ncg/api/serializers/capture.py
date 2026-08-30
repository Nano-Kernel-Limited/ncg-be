from rest_framework import serializers

from ncg.capture.models import CaptureEvent, CaptureFrame, Recording
from ncg.common.enums import CapturePhase


class TriggerCaptureSerializer(serializers.Serializer):
    phase = serializers.ChoiceField(choices=CapturePhase.choices)


class CaptureEventSerializer(serializers.ModelSerializer):
    upload_rate = serializers.SerializerMethodField()

    class Meta:
        model = CaptureEvent
        fields = (
            "id", "session", "phase", "triggered_at",
            "expected_frames", "received_frames", "upload_rate",
        )

    def get_upload_rate(self, obj):
        if not obj.expected_frames:
            return None
        return round(obj.received_frames / obj.expected_frames, 3)


class FrameSerializer(serializers.ModelSerializer):
    """
    Note what is absent: no image URL by default.

    A still is fetched through an explicit, audited endpoint — viewing a frame
    is an event, not a side effect of listing one. `image_available` tells the
    UI whether there is anything left to ask for.
    """

    classroom_name = serializers.CharField(source="classroom.name", read_only=True)
    school_name = serializers.CharField(source="classroom.school.name", read_only=True)
    phase = serializers.CharField(source="capture_event.phase", read_only=True)
    image_available = serializers.BooleanField(read_only=True)

    class Meta:
        model = CaptureFrame
        fields = (
            "id", "classroom", "classroom_name", "school_name", "phase",
            "headcount", "confidence", "model_version", "method",
            "review_state", "correction_reason", "reviewed_at",
            "image_available", "storage_region", "purge_after", "purged_at",
            "uploaded_at", "latency_ms",
        )
        read_only_fields = fields


class CorrectFrameSerializer(serializers.Serializer):
    headcount = serializers.IntegerField(min_value=0, max_value=500)
    reason = serializers.CharField(max_length=255)


class BulkConfirmSerializer(serializers.Serializer):
    frame_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)


class RecordingSerializer(serializers.ModelSerializer):
    """
    No `object_key` or `egress_id` — storage-backend and media-plane detail,
    not API surface. `file` is the one path a client ever needs, filled in
    by the view since it depends on the session and recording ids in the
    URL, neither of which the model itself holds a reference to build from.
    `is_ready` is what the device app checks before offering "Watch" at
    all — a recording still being finalised has nothing at `file` yet.
    """

    file = serializers.SerializerMethodField()
    is_ready = serializers.BooleanField(read_only=True)

    class Meta:
        model = Recording
        fields = ("id", "session", "started_at", "ended_at", "content_type", "size_bytes", "is_ready", "file")
        read_only_fields = fields

    def get_file(self, obj):
        return f"/api/scheduling/sessions/{obj.session_id}/recordings/{obj.pk}/file"
