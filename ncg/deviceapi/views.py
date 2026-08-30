from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ncg.common.enums import SessionState
from ncg.devices import api as devices
from ncg.media import api as media
from ncg.scheduling.models import Session

from .authentication import DeviceCertificateAuthentication


class DeviceView(APIView):
    authentication_classes = [DeviceCertificateAuthentication]
    permission_classes = []

    @property
    def device(self):
        return self.request.auth


class CurrentSessionView(DeviceView):
    """
    GET /device/session/current

    How a classroom device finds out a lesson has started — it has no
    schedule of its own and is never pushed one. A minimal, hand-picked
    response: a device holds no role and no scope, so it gets no audience
    rules or org-hierarchy detail, only what it needs to show a waiting
    screen and join the stage room.
    """

    def get(self, request):
        session = (
            Session.objects.filter(state=SessionState.LIVE, invitations__classroom=self.device.classroom)
            .select_related("teacher", "subject")
            .first()
        )
        if not session:
            return Response({"session": None})
        return Response({
            "session": {
                "id": session.pk,
                "title": session.title,
                "teacher_name": f"{session.teacher.first_name} {session.teacher.last_name}".strip()
                    or session.teacher.username,
                "subject_name": session.subject.name,
                "grade": session.grade,
            }
        })


class SessionEndpointsView(DeviceView):
    """
    GET /device/session/{id}/endpoints

    The most important endpoint in Phase 1, and it does almost nothing.

    Devices must never hold a hardcoded endpoint. The fleet is third-party
    supplied and maintained; pushing configuration to 1,500,000 devices is not a
    dependency anyone should accept. So the device asks, every join, and the
    control plane answers with wherever the bytes currently live. In Phase 1
    every answer names the national data centre.
    """

    def get(self, request, session_id):
        return Response(devices.endpoints_for_device(self.device))


class StageTokenView(DeviceView):
    """
    POST /device/session/{id}/stage-token

    Only granted to a device whose classroom is actually invited to this
    session — being on the network is not being in the audience. The stage
    room is separate from the broadcast room precisely so this handful of
    interactive joins per session can never be mistaken for, or disturb, the
    LL-HLS playback path every other device in the audience is on.
    """

    def post(self, request, session_id):
        try:
            session = Session.objects.get(pk=session_id)
        except Session.DoesNotExist:
            raise NotFound("no such session")
        if session.state != SessionState.LIVE:
            raise ValidationError(f"session is {session.state}, not LIVE")
        if not session.invitations.filter(classroom=self.device.classroom).exists():
            raise PermissionDenied("classroom is not invited to this session")
        return Response(media.stage_token(session, self.device.classroom))


class CaptureUploadView(DeviceView):
    """
    POST /device/capture/{event_id}/frame

    One of the two routes an edge process serves. It writes bytes to the local
    object store and a row to the national database, and it makes no
    authorisation decision of any kind.
    """

    def post(self, request, event_id):
        raise NotImplementedError("verify signature + nonce, then ncg.capture.api.accept_frame")


class HeartbeatView(DeviceView):
    """
    POST /device/heartbeat

    Path A: straight to the telemetry store, never through Postgres.
    """

    def post(self, request):
        raise NotImplementedError("write to the telemetry database")
