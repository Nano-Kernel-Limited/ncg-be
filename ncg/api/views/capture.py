from django.db import transaction
from django.db.models import Case, IntegerField, Value, When
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ncg.access import api as access
from ncg.audit import api as audit
from ncg.capture import api as capture
from ncg.capture import storage
from ncg.capture.models import CaptureEvent, CaptureFrame
from ncg.common.enums import AttendanceMethod, SessionState
from ncg.outbox import api as outbox
from ncg.scheduling.models import Session

from ..permissions import IsAuthenticatedStaff
from ..serializers.capture import (
    BulkConfirmSerializer,
    CaptureEventSerializer,
    CorrectFrameSerializer,
    FrameSerializer,
    RecordingSerializer,
    TriggerCaptureSerializer,
)
from .base import ScopedAPIView


class TriggerCaptureView(ScopedAPIView):
    """
    The teacher's own "capture now" button. Restricted to the presenting
    teacher, same as go-live/end-live — this is a live-in-the-room action,
    not something a coordinator triggers on someone else's behalf.
    """

    def post(self, request, session_id):
        session = Session.objects.get(pk=session_id)
        if session.teacher_id != request.user.pk:
            raise PermissionDenied("only the presenting teacher may do this")
        if session.state != SessionState.LIVE:
            raise ValidationError(f"session is {session.state}, not LIVE")

        serializer = TriggerCaptureSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        event = capture.trigger(session, serializer.validated_data["phase"], request.user)
        return Response(CaptureEventSerializer(event).data, status=status.HTTP_201_CREATED)


class ReviewQueueView(ScopedAPIView):
    """
    The contact sheet — lowest confidence first.

    Human attention goes where the machine was least sure, not to whatever
    sorted first. That ordering is the entire point of the screen.
    """

    def get(self, request, session_id):
        frames = (
            CaptureFrame.objects.filter(capture_event__session_id=session_id)
            .select_related("classroom", "classroom__school", "capture_event")
            .annotate(
                # Alphabetical review_state would put CONFIRMED first and bury
                # the frames that actually need a human. Unreviewed first,
                # then lowest confidence — which is the point of the screen.
                review_rank=Case(
                    When(review_state=CaptureFrame.Review.PENDING, then=Value(0)),
                    default=Value(1),
                    output_field=IntegerField(),
                )
            )
            .order_by("review_rank", "confidence")
        )
        if not frames.exists():
            raise NotFound("no frames for this session")
        access.require_scope(request.user, frames.first().classroom.school)

        state = request.query_params.get("review_state")
        if state:
            frames = frames.filter(review_state=state)

        # Chronological, not alphabetical — ordering by phase name puts END
        # before START, which reads as the lesson running backwards.
        events = CaptureEvent.objects.filter(session_id=session_id).order_by("triggered_at")
        return Response(
            {
                "events": CaptureEventSerializer(events, many=True).data,
                "frames": FrameSerializer(frames[:500], many=True).data,
            }
        )


class FrameImageView(ScopedAPIView):
    """
    Viewing a still is an audited event, not a side effect of listing one.

    Scoped to the session's teacher and the school principal by policy; everyone
    above sees counts only. That scoping is an assumption carried from the
    design and is flagged as an open question — it is enforced here so that
    changing it is one edit.
    """

    def get(self, request, frame_id):
        frame = CaptureFrame.objects.select_related(
            "classroom__school", "capture_event__session"
        ).get(pk=frame_id)
        access.require_scope(request.user, frame.classroom.school)

        if not frame.image_available:
            return Response(
                {"detail": "image has been purged", "purged_at": frame.purged_at},
                status=status.HTTP_410_GONE,
            )

        url = storage.presigned_get(frame.storage_region, frame.object_key)
        audit.record(
            action=audit.FRAME_VIEWED, target_type="capture_frame", target_id=frame.pk,
            actor=request.user, scope_node_id=frame.classroom.school_id,
        )
        return Response({"url": url, "expires_in": 300})


class ConfirmFramesView(ScopedAPIView):
    """Bulk confirm. Most of a review is agreeing with the machine."""

    @transaction.atomic
    def post(self, request):
        serializer = BulkConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        frames = CaptureFrame.objects.select_related("classroom__school").filter(
            pk__in=serializer.validated_data["frame_ids"]
        )
        for frame in frames:
            access.require_scope(request.user, frame.classroom.school)

        updated = frames.update(
            review_state=CaptureFrame.Review.CONFIRMED,
            reviewed_by_id=request.user.pk,
            reviewed_at=timezone.now(),
        )
        return Response({"confirmed": updated})


class CorrectFrameView(ScopedAPIView):
    """
    A correction always carries a reason.

    Detection accuracy in real rooms is an open question — backlighting, dense
    seating and wide-angle distortion all degrade it — so corrections are
    expected, and the reason is what makes them evidence rather than noise.
    """

    @transaction.atomic
    def post(self, request, frame_id):
        serializer = CorrectFrameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        frame = CaptureFrame.objects.select_related(
            "classroom__school", "capture_event__session"
        ).get(pk=frame_id)
        access.require_scope(request.user, frame.classroom.school)

        before = frame.headcount
        frame.headcount = serializer.validated_data["headcount"]
        frame.correction_reason = serializer.validated_data["reason"]
        frame.method = AttendanceMethod.CORRECTED
        frame.review_state = CaptureFrame.Review.CORRECTED
        frame.reviewed_by_id = request.user.pk
        frame.reviewed_at = timezone.now()
        frame.save()

        audit.record(
            action=audit.HEADCOUNT_CORRECTED, target_type="capture_frame", target_id=frame.pk,
            actor=request.user, scope_node_id=frame.classroom.school_id,
            before=before, after=frame.headcount, reason=frame.correction_reason,
        )

        # Path B. The correction and its outbox row commit together, so the fact
        # store can never hold a figure Postgres does not have. `version` is what
        # makes the late correction replace the figure it corrects rather than
        # being added to it.
        outbox.enqueue(
            outbox.ATTENDANCE,
            dedup_key=f"{frame.capture_event.session_id}:{frame.classroom_id}",
            payload={
                "session_id": frame.capture_event.session_id,
                "classroom_id": frame.classroom_id,
                "phase": frame.capture_event.phase,
                "headcount": frame.headcount,
                "method": frame.method,
            },
            version=frame.version,
        )
        return Response(FrameSerializer(frame).data)


class SessionRecordingsView(APIView):
    """
    Read-only: recording is started from `SessionRecordingStartView` and
    finished from `SessionEndLiveView`, both driven by the presenting
    teacher's own lifecycle actions rather than a separate upload step here.
    This just lists what's there for anyone the recording reaches — the
    presenting teacher, or a caller whose scope covers a classroom this
    session actually invited (see `capture.may_view_recording`).
    """

    permission_classes = [IsAuthenticatedStaff]

    def get(self, request, session_id):
        session = Session.objects.get(pk=session_id)
        if not capture.may_view_recording(request.user, session):
            raise PermissionDenied("this recording is outside your scope")
        recordings = capture.recordings_for(session)
        return Response(RecordingSerializer(recordings, many=True).data)


class RecordingFileView(APIView):
    """
    A presigned URL, not the bytes — same shape as `FrameImageView` for a
    still, and the same reason: the object store answers this request
    directly, store-to-browser, and Django is never in the download path.
    LiveKit Egress already uploaded straight to the bucket over S3 (see
    `ncg.media.start_room_recording`); this view's only job is deciding
    whether this caller is allowed to ask for the URL at all.
    """

    permission_classes = [IsAuthenticatedStaff]

    def get(self, request, session_id, recording_id):
        session = Session.objects.get(pk=session_id)
        if not capture.may_view_recording(request.user, session):
            raise PermissionDenied("this recording is outside your scope")
        recording = session.recordings.get(pk=recording_id)
        if not recording.is_ready:
            raise NotFound("this recording hasn't finished processing yet")
        url = storage.presigned_get(recording.storage_region, recording.object_key)
        return Response({"url": url, "expires_in": 300})
