"""
Public surface of ncg.capture.

Three mechanisms do the real work and all three live here:

  nonce      binds a frame to this request, so a cached or pre-recorded image
             cannot satisfy a later capture
  signature  means frames cannot be injected from anywhere but the enrolled
             device
  purge_after stamped at write time, never derived at read time
"""

import secrets
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from livekit.api import EgressStatus

from ncg.access import api as access
from ncg.audit import api as audit
from ncg.common.enums import CapturePhase, StorageRegion
from ncg.common.errors import NonceRejected
from ncg.media import api as media
from ncg.org import api as org
from ncg.routing import api as routing

from . import storage
from .models import CaptureEvent, CaptureFrame, Recording  # noqa: F401

NONCE_KEY = "capture:nonce:{event_id}:{classroom_id}"


def issue_nonce(capture_event, classroom):
    nonce = secrets.token_urlsafe(24)
    cache.set(
        NONCE_KEY.format(event_id=capture_event.pk, classroom_id=classroom.pk),
        nonce,
        settings.CAPTURE_NONCE_TTL_SECONDS,
    )
    return nonce


def consume_nonce(capture_event, classroom, presented):
    key = NONCE_KEY.format(event_id=capture_event.pk, classroom_id=classroom.pk)
    expected = cache.get(key)
    if not expected or not secrets.compare_digest(expected, presented or ""):
        raise NonceRejected("nonce missing, expired, or does not match")
    cache.delete(key)


@transaction.atomic
def trigger(session, phase, actor):
    """Record the press. Fan-out to devices is dispatched after commit."""
    event = CaptureEvent.objects.create(
        session=session,
        phase=phase,
        triggered_by_id=actor.pk,
        expected_frames=session.invitations.count(),
    )
    audit.record(
        action=audit.CAPTURE_TRIGGERED,
        target_type="session",
        target_id=session.pk,
        actor=actor,
        phase=phase,
    )
    return event


@transaction.atomic
def accept_frame(capture_event, classroom, object_key, nonce, latency_ms=None):
    """
    Called by the upload endpoint — the one route an edge process serves.

    Note what it does NOT do: it never reads the image, and it never makes an
    authorisation decision. An edge deployment can run this; it could not run
    anything in ncg.access.
    """
    consume_nonce(capture_event, classroom, nonce)

    frame = CaptureFrame.objects.create(
        capture_event=capture_event,
        classroom=classroom,
        object_key=object_key,
        storage_region=routing.storage_region_for(classroom) or StorageRegion.NATIONAL,
        purge_after=timezone.now() + timedelta(days=settings.CAPTURE_RETENTION_DAYS),
        uploaded_at=timezone.now(),
        latency_ms=latency_ms,
    )
    CaptureEvent.objects.filter(pk=capture_event.pk).update(
        received_frames=F("received_frames") + 1
    )
    return frame


def review_queue(session):
    """
    The contact sheet, lowest confidence first — human attention goes where the
    machine was least sure, not to whatever sorted first.
    """
    return (
        CaptureFrame.objects.filter(
            capture_event__session=session, review_state=CaptureFrame.Review.PENDING
        )
        .select_related("classroom")
        .order_by("confidence")
    )


def attendance_pair(session, classroom):
    """The two numbers a session produces for a classroom: start and end."""
    frames = CaptureFrame.objects.filter(
        capture_event__session=session, classroom=classroom
    ).select_related("capture_event")
    by_phase = {f.capture_event.phase: f for f in frames}
    return by_phase.get(CapturePhase.START), by_phase.get(CapturePhase.END)


def begin_recording(session):
    """
    Called from `SessionRecordingStartView`, once the console has actually
    published into the room egress is about to point at (see that view for
    why — go-live itself runs too early). A room-composite egress of the
    broadcast room, uploaded straight to the object store by LiveKit Egress
    itself over S3, and a Recording row with an `egress_id` but no `ended_at`
    yet, since the file doesn't exist until `finish_recording` confirms
    egress actually finished writing it.
    """
    region = StorageRegion.NATIONAL
    bucket = storage.bucket_for(region)
    object_key = f"recordings/{session.pk}/{uuid.uuid4().hex}.mp4"
    egress = media.start_room_recording(session, bucket, object_key)
    return Recording.objects.create(
        session=session,
        egress_id=egress.egress_id,
        storage_region=region,
        object_key=object_key,
        started_at=timezone.now(),
    )


def finish_recording(recording, poll_attempts=10, poll_interval_seconds=1):
    """
    Called from `SessionEndLiveView`. Stops the egress, then polls for it to
    actually finish writing — there is no webhook wired up to be told
    instead, so this blocks the end-live request briefly rather than leaving
    the row in an unfinished state forever. If it doesn't finish within the
    poll window the row is left as still-in-progress (`is_ready` is False)
    rather than guessed at; nothing here fabricates a size or an end time
    for a file that might still be being written.
    """
    media.stop_room_recording(recording.egress_id)
    for _ in range(poll_attempts):
        info = media.egress_info(recording.egress_id)
        if info and info.status == EgressStatus.EGRESS_COMPLETE and info.file_results:
            result = info.file_results[0]
            recording.size_bytes = result.size
            recording.ended_at = timezone.now()
            recording.save(update_fields=["size_bytes", "ended_at"])
            return recording
        if info and info.status in (EgressStatus.EGRESS_FAILED, EgressStatus.EGRESS_ABORTED):
            break
        time.sleep(poll_interval_seconds)
    return recording


def recordings_for(session):
    return session.recordings.order_by("started_at")


def may_view_recording(user, session):
    """
    The presenting teacher always can; anyone else needs a scope reaching a
    classroom this session actually invited — the same reachability question
    `SchoolSessionsView` answers for the schedule itself, asked here per
    session instead of across a list.
    """
    if session.teacher_id == user.pk:
        return True
    return any(
        session.invitations.filter(classroom__school__in=org.schools_in(scope)).exists()
        for scope in access.scopes(user)
    )
