from django.db import models

from ncg.classrooms.models import Classroom
from ncg.common.enums import AttendanceMethod, CapturePhase, StorageRegion
from ncg.common.models import TimeStampedModel, VersionedModel
from ncg.scheduling.models import Session


class CaptureEvent(TimeStampedModel):
    """
    One press of the Capture button: a command fanned out to every invited
    classroom, at session start or at session end. The teacher decides when;
    the data centre counts.
    """

    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="capture_events")
    phase = models.CharField(max_length=8, choices=CapturePhase.choices)
    triggered_at = models.DateTimeField(auto_now_add=True, db_index=True)
    triggered_by_id = models.BigIntegerField()

    expected_frames = models.PositiveIntegerField(default=0)
    received_frames = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "capture_event"
        constraints = [
            models.UniqueConstraint(
                fields=["session", "phase"], name="one_capture_per_session_phase"
            )
        ]


class CaptureFrame(VersionedModel):
    """
    One still from one classroom, and the number derived from it.

    The image and the count have deliberately different lifetimes. `object_key`
    is nulled and the object deleted at `purge_after`; `headcount` survives
    permanently. That split is what makes purging imagery cost no analytics.

    `storage_region` is written from day one and defaults to national. In Phase 2
    a frame from a state data centre carries `state` and the object never
    crosses a state line.
    """

    class Review(models.TextChoices):
        PENDING = "PENDING", "Awaiting review"
        CONFIRMED = "CONFIRMED", "Confirmed"
        CORRECTED = "CORRECTED", "Corrected"

    capture_event = models.ForeignKey(
        CaptureEvent, on_delete=models.CASCADE, related_name="frames"
    )
    classroom = models.ForeignKey(Classroom, on_delete=models.PROTECT, related_name="frames")

    # --- the image, which expires ---
    object_key = models.CharField(max_length=255, blank=True, null=True)
    storage_region = models.CharField(
        max_length=16, choices=StorageRegion.choices, default=StorageRegion.NATIONAL, db_index=True
    )
    purge_after = models.DateTimeField(db_index=True)
    purged_at = models.DateTimeField(null=True, blank=True)

    # --- the number, which does not ---
    headcount = models.PositiveSmallIntegerField(null=True, blank=True)
    confidence = models.FloatField(null=True, blank=True)
    model_version = models.CharField(max_length=32, blank=True)
    method = models.CharField(
        max_length=16, choices=AttendanceMethod.choices, default=AttendanceMethod.DETECTED
    )

    review_state = models.CharField(max_length=16, choices=Review.choices, default=Review.PENDING)
    reviewed_by_id = models.BigIntegerField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    correction_reason = models.CharField(max_length=255, blank=True)

    uploaded_at = models.DateTimeField(null=True, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = "capture_frame"
        constraints = [
            models.UniqueConstraint(
                fields=["capture_event", "classroom"], name="one_frame_per_classroom_per_capture"
            )
        ]
        indexes = [
            # The retention sweep. Partial, because purged rows are the majority
            # after the first window and must not be scanned again.
            models.Index(
                fields=["purge_after"],
                name="frame_purge_due_idx",
                condition=models.Q(purged_at__isnull=True, object_key__isnull=False),
            ),
            models.Index(fields=["review_state", "confidence"]),
        ]

    @property
    def image_available(self):
        return self.object_key is not None and self.purged_at is None


class Recording(TimeStampedModel):
    """
    A session's own video — a LiveKit room-composite egress of the broadcast
    room, started the moment the teacher goes live and stopped when they end
    the session. Kept apart from `CaptureFrame`: a still is evidence for an
    attendance count, a recording is the lesson itself, and the two have no
    shared lifecycle or retention rule.

    `egress_id` and `object_key` are written at start — `object_key` has to
    be, since it's what tells egress where in the bucket to put the file, so
    it exists before the file does and can't be used to tell whether the
    recording is actually done. `size_bytes`/`ended_at` are filled in only
    once `finish_recording` polls egress and gets EGRESS_COMPLETE back — a
    row with `ended_at` unset is still in progress, or never finished at
    all, and `is_ready` is the one place that distinction is spelled out so
    nothing else has to re-derive it.
    """

    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="recordings")
    egress_id = models.CharField(max_length=64, blank=True)
    storage_region = models.CharField(
        max_length=16, choices=StorageRegion.choices, default=StorageRegion.NATIONAL
    )
    object_key = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=64, default="video/mp4")
    size_bytes = models.PositiveIntegerField(null=True, blank=True)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "recording"
        indexes = [models.Index(fields=["session"])]

    def __str__(self):
        return f"recording of session {self.session_id} ({self.egress_id})"

    @property
    def is_ready(self):
        return self.ended_at is not None
