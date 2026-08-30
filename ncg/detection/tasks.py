"""
Head detection.

Detection, never recognition. No face embeddings, no biometric templates, no
student identity — the model returns a number and a confidence, and there is
nowhere in the schema to put anything else even if a future model offered it.

This runs on the `detect` queue, which is why it is the only role that wants
many cores and the only one that can lag without harming anything: a late
headcount delays a contact sheet, not a lesson.
"""

from celery import shared_task
from django.db import transaction
from django.db.models import F

from ncg.common.enums import AttendanceMethod
from ncg.outbox import api as outbox

MODEL_VERSION = "headcount-v0"


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def detect_headcount(self, frame_id):
    from ncg.capture.models import CaptureFrame

    frame = CaptureFrame.objects.select_related("classroom", "capture_event").get(pk=frame_id)
    if not frame.image_available:
        return None

    count, confidence = run_model(frame)

    # `.update()`, not `frame.save()` — this runs off the `detect` queue at
    # headcount-detection volume, and a full model round-trip per frame just
    # to pick up VersionedModel.save()'s version bump would be wasteful. The
    # version still has to increment by hand, though: it is what lets a fact
    # this row is about to enqueue below replace a stale one in ClickHouse
    # (ReplacingMergeTree(version)) instead of colliding with it.
    with transaction.atomic():
        CaptureFrame.objects.filter(pk=frame.pk).update(
            headcount=count,
            confidence=confidence,
            model_version=MODEL_VERSION,
            method=AttendanceMethod.DETECTED,
            version=F("version") + 1,
        )
        frame.refresh_from_db(fields=["version"])
        # Path B. Without this, only a human CORRECTION ever reached the fact
        # store (see CorrectFrameView) — every detected-and-never-corrected
        # headcount, the overwhelming majority, would be permanently invisible
        # to analytics despite living in Postgres the whole time.
        outbox.enqueue(
            outbox.ATTENDANCE,
            dedup_key=f"{frame.capture_event_id}:{frame.classroom_id}",
            payload={
                "session_id": frame.capture_event.session_id,
                "classroom_id": frame.classroom_id,
                "phase": frame.capture_event.phase,
                "headcount": count,
                "method": AttendanceMethod.DETECTED,
            },
            version=frame.version,
        )
    return count


def run_model(frame):
    """
    Fetches the object, runs inference, returns (headcount, confidence).

    Accuracy in real rooms is an open question — backlighting, dense seating and
    wide-angle distortion all degrade head detection, and none of that shows up
    in a pilot shot in good light. The review workflow exists because this
    number is expected to be wrong sometimes.
    """
    raise NotImplementedError("wire to the detection model in the inference spike")
