from celery import shared_task
from django.db import transaction
from django.utils import timezone

from ncg.audit import api as audit

from .models import CaptureFrame

PURGE_BATCH = 1000


@shared_task
def purge_expired_frames():
    """
    The retention sweep.

    With no geographic containment in Phase 1, the retention window is the
    PRIMARY privacy control rather than one of several. This task is therefore
    load-bearing compliance machinery, not housekeeping: it deletes the object,
    nulls the key, and leaves the headcount untouched.
    """
    due = CaptureFrame.objects.filter(
        purge_after__lte=timezone.now(), purged_at__isnull=True, object_key__isnull=False
    )[:PURGE_BATCH]

    from ncg.capture.storage import delete_object

    purged = 0
    for frame in due:
        delete_object(frame.storage_region, frame.object_key)
        with transaction.atomic():
            CaptureFrame.objects.filter(pk=frame.pk).update(
                object_key=None, purged_at=timezone.now()
            )
            audit.record(
                action=audit.FRAME_PURGED,
                target_type="capture_frame",
                target_id=frame.pk,
                region=frame.storage_region,
            )
        purged += 1
    return purged
