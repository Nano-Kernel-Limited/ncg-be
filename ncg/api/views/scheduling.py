import logging
import secrets

from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ncg.access import api as access
from ncg.audit import api as audit
from ncg.capture import api as capture
from ncg.classrooms.models import Classroom
from ncg.common.db import dashboard_db
from ncg.common.enums import Role, SessionState
from ncg.insights import clickhouse
from ncg.media import api as media
from ncg.org import api as org
from ncg.org.models import OrgUnit
from ncg.outbox import api as outbox
from ncg.scheduling import api as scheduling
from ncg.scheduling.models import Session, SessionAudience
from ncg.staff.models import Subject

from ..permissions import IsAuthenticatedStaff
from ..serializers.capture import RecordingSerializer
from ..serializers.scheduling import (
    CreateSessionSerializer,
    InvitationSerializer,
    SessionSerializer,
    SubjectSerializer,
)
from .base import ScopedAPIView, ordering_param, paginate

logger = logging.getLogger(__name__)

SESSION_ORDERING = {
    "scheduled_start": ("scheduled_start",),
    "title": ("title",),
    "teacher": ("teacher__first_name", "teacher__last_name"),
    "subject": ("subject__name",),
    "grade": ("grade",),
    "state": ("state",),
}


def _filter_sessions(qs, request):
    """The query-param filters every session list shares, regardless of how
    the base queryset itself was scoped."""
    qp = request.query_params
    state = qp.get("state")
    if state:
        qs = qs.filter(state=state)
    teacher = qp.get("teacher")
    if teacher:
        qs = qs.filter(teacher_id=teacher)
    subject = qp.get("subject")
    if subject:
        qs = qs.filter(subject_id=subject)
    grade = qp.get("grade")
    if grade:
        qs = qs.filter(grade=grade)
    scheduled_after = qp.get("scheduled_after")
    if scheduled_after:
        qs = qs.filter(scheduled_start__gte=scheduled_after)
    scheduled_before = qp.get("scheduled_before")
    if scheduled_before:
        qs = qs.filter(scheduled_start__lte=scheduled_before)
    return qs.order_by(*ordering_param(request, SESSION_ORDERING, ("-scheduled_start",)))


class SessionListView(ScopedAPIView):
    """
    "What can I administer" — a session is visible here when its audience
    rule sits at or beneath the caller's own scope, the same direction
    `access.may_act_on` checks everywhere else. That is deliberately not
    the same question as "does this session reach me": a state audience
    rule reaches every school in the state, but a single school coordinator
    has no business seeing (let alone managing) a state-wide rule's detail.
    `SchoolSessionsView` below answers the reach question instead, from the
    expanded invitations, for exactly the callers who need it.
    """

    def get(self, request):
        node = self.scope_node()
        qs = (
            Session.objects.using(dashboard_db())
            .filter(audience_rules__scope_node__in=org.subtree(node))
            .select_related("teacher", "subject")
            .prefetch_related("audience_rules__scope_node")
            .annotate(invitation_count=Count("invitations", distinct=True))
            .distinct()
        )
        return Response(paginate(request, _filter_sessions(qs, request), SessionSerializer,
                                  default_limit=50, max_limit=200))


class SchoolSessionsView(ScopedAPIView):
    """
    "What's reaching my school" — the school-coordinator schedule needs this,
    not `SessionListView` above: a school coordinator's own scope is a leaf
    with nothing beneath it, so the audience-rule-subtree test up there can
    only ever match a rule written at the exact school, never the district or
    state rule that actually expanded down into this school's classrooms.
    Reachability is read from `SessionInvitation`, the expanded result, so it
    is correct regardless of which level the rule itself was written at.
    """

    def get(self, request):
        node = self.scope_node()
        qs = (
            Session.objects.using(dashboard_db())
            .filter(invitations__classroom__school__in=org.schools_in(node))
            .select_related("teacher", "subject")
            .prefetch_related("audience_rules__scope_node")
            .annotate(invitation_count=Count("invitations", distinct=True))
            .distinct()
        )
        return Response(paginate(request, _filter_sessions(qs, request), SessionSerializer,
                                  default_limit=50, max_limit=200))

    @transaction.atomic
    def post(self, request):
        serializer = CreateSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        audience = data.pop("audience")

        # The teacher must be reachable too, not just the audience — otherwise
        # a coordinator in one state could schedule a session presented by a
        # teacher who belongs to another state entirely.
        self._require_teacher_reachable(request.user, data["teacher"])

        # Every rule must sit inside the caller's scope. Otherwise a coordinator
        # could schedule into a district they cannot see.
        nodes = []
        for rule in audience:
            node = rule["scope_node"] if isinstance(rule["scope_node"], OrgUnit) \
                else OrgUnit.objects.get(pk=rule["scope_node"])
            access.require_scope(request.user, node)
            nodes.append((node, rule.get("grade")))

        session = Session.objects.create(**data)
        SessionAudience.objects.bulk_create(
            [SessionAudience(session=session, scope_node=node, grade=grade)
             for node, grade in nodes]
        )
        expanded = scheduling.expand_audience(session)

        payload = SessionSerializer(session).data
        payload["invitation_count"] = expanded
        return Response(payload, status=status.HTTP_201_CREATED)

    def _require_teacher_reachable(self, actor, teacher):
        """Mirrors UserDetailView.assert_reachable — visible/usable only if
        one of the teacher's own scopes sits inside the caller's."""
        for assignment in access.assignments(teacher):
            if assignment.role == Role.TEACHER and access.may_act_on(actor, assignment.scope_node):
                return
        raise PermissionDenied("teacher is outside your scope")


class MySessionsView(APIView):
    """
    A teacher's own sessions — the ones they present, not the ones reaching
    their school as an audience member. Those are different lists: a
    session's audience is who *receives* it, and a teacher's own classroom
    is not necessarily one of them, so `SessionListView`'s scope-filtered
    query above can't answer "what am I teaching" — it can only answer
    "what is reaching me". No scope check is needed here either: being the
    teacher on a session already is the authority to see it.
    """

    permission_classes = [IsAuthenticatedStaff]

    def get(self, request):
        qs = (
            Session.objects.filter(teacher=request.user)
            .select_related("subject")
            .annotate(invitation_count=Count("invitations", distinct=True))
        )
        state = request.query_params.get("state")
        if state:
            qs = qs.filter(state=state)
        qs = qs.order_by(*ordering_param(request, SESSION_ORDERING, ("-scheduled_start",)))
        return Response(paginate(request, qs, SessionSerializer, default_limit=50, max_limit=200))


class SessionDetailView(ScopedAPIView):
    def get(self, request, session_id):
        session = self.load(session_id)
        payload = SessionSerializer(session).data
        payload["invitation_count"] = session.invitations.count()
        return Response(payload)

    def load(self, session_id):
        session = (
            Session.objects.select_related("teacher", "subject")
            .prefetch_related("audience_rules__scope_node")
            .get(pk=session_id)
        )
        # The presenting teacher can always reach their own session. Audience
        # scope reachability is about who a session is broadcast *to* — the
        # teacher's own school is not necessarily one of those rules, so
        # checking only audience_rules here would lock the presenter out of
        # their own session the moment its audience is drawn wider than their
        # single school (a district, a state).
        if session.teacher_id == self.request.user.pk:
            return session
        for rule in session.audience_rules.all():
            if access.may_act_on(self.request.user, rule.scope_node):
                return session
        raise PermissionDenied("session is outside your scope")


class SessionExpandView(SessionDetailView):
    """
    Re-expand the rules. Idempotent, and the reason the rule is stored rather
    than only its result: a school onboarded after scheduling is picked up here.
    """

    def post(self, request, session_id):
        session = self.load(session_id)
        if session.state == SessionState.ENDED:
            return Response({"detail": "session has ended"}, status=status.HTTP_400_BAD_REQUEST)
        created = scheduling.expand_audience(session)
        return Response({"added": created, "total": session.invitations.count()})


class _TeacherOwnedSessionView(ScopedAPIView):
    """
    Shared by go-live and end-live: authority here is "you are the person
    presenting this session", not "you can see into this scope" — the
    coordinator who scheduled it cannot start or stop it on the teacher's
    behalf, and scope containment (which the read/expand views check
    instead) is beside the point.
    """

    def _load_as_teacher(self, session_id):
        session = Session.objects.select_for_update().get(pk=session_id)
        if session.teacher_id != self.request.user.pk:
            raise PermissionDenied("only the presenting teacher may do this")
        return session


class SessionGoLiveView(_TeacherOwnedSessionView):
    """
    The one state transition that turns a schedule into a broadcast. Nothing
    upstream of this has ever needed a real `room_name` — it's minted here,
    once, the moment a session actually starts, not at scheduling time.

    Recording is NOT started here, on purpose: a room-composite egress needs
    a room that already exists on the media server, and this view runs
    before the teacher's browser has connected to anything — LiveKit answers
    "requested room does not exist" if asked any earlier. See
    `SessionRecordingStartView`, called once the console has actually
    published into the room.
    """

    @transaction.atomic
    def post(self, request, session_id):
        session = self._load_as_teacher(session_id)
        if session.state != SessionState.SCHEDULED:
            raise ValidationError(f"session is {session.state}, not SCHEDULED")

        session.room_name = f"sess-{session.pk}-{secrets.token_hex(4)}"
        session.started_at = timezone.now()
        session.state = SessionState.LIVE
        session.save()

        audit.record(
            action=audit.SESSION_STARTED, target_type="session", target_id=session.pk,
            actor=request.user, room_name=session.room_name,
        )
        return Response(SessionSerializer(session).data)


class SessionEndLiveView(_TeacherOwnedSessionView):
    """
    Stops and finalises the recording after the state transition commits —
    finalising means polling egress for up to ~10s, which is not work a
    database transaction should be held open across. Also best-effort: a
    session ends on the teacher's say whether or not its recording finished
    cleanly.
    """

    def post(self, request, session_id):
        with transaction.atomic():
            session = self._load_as_teacher(session_id)
            if session.state != SessionState.LIVE:
                raise ValidationError(f"session is {session.state}, not LIVE")

            session.ended_at = timezone.now()
            session.state = SessionState.ENDED
            session.save()

            audit.record(
                action=audit.SESSION_ENDED, target_type="session", target_id=session.pk,
                actor=request.user,
            )

            # Path B. One row per classroom this broadcast actually reached —
            # "hours classes ran" means different totals to a school (sum
            # duration over its own classroom ids) and a state (sum over
            # every school beneath it), and both read off the same rows
            # rather than one denormalised per-session figure that would
            # have to be re-derived per scope on every read.
            duration_seconds = int((session.ended_at - session.started_at).total_seconds())
            for classroom_id in session.invitations.values_list("classroom_id", flat=True):
                outbox.enqueue(
                    outbox.SESSION_COMPLETED,
                    dedup_key=f"{session.pk}:{classroom_id}",
                    payload={
                        "session_id": session.pk,
                        "classroom_id": classroom_id,
                        "teacher_id": session.teacher_id,
                        "subject_id": session.subject_id,
                        "grade": session.grade,
                        "duration_seconds": duration_seconds,
                    },
                    version=session.version,
                )

        recording = session.recordings.filter(ended_at__isnull=True).order_by("-started_at").first()
        if recording:
            try:
                capture.finish_recording(recording)
            except Exception:
                logger.exception("recording failed to finish for session %s", session.pk)
        return Response(SessionSerializer(session).data)


class PublisherTokenView(_TeacherOwnedSessionView):
    """
    Mints the token the teacher's browser publishes with. Only valid once the
    session is actually LIVE — `room_name` doesn't exist before then, and a
    token for a room nobody has created yet is not useful to anyone.
    """

    @transaction.atomic
    def post(self, request, session_id):
        session = self._load_as_teacher(session_id)
        if session.state != SessionState.LIVE:
            raise ValidationError(f"session is {session.state}, not LIVE")
        return Response(media.publisher_token(session, request.user))


class SessionRecordingStartView(_TeacherOwnedSessionView):
    """
    Called once the console has actually published into the broadcast room
    — not from go-live, which runs too early for the room to exist yet (see
    `SessionGoLiveView`). Idempotent: `leave`/`resume` calls `connectRooms`
    again and this along with it, and a session already holding a Recording
    row is left alone rather than double-started into a second egress job
    nobody asked for.
    """

    @transaction.atomic
    def post(self, request, session_id):
        session = self._load_as_teacher(session_id)
        if session.state != SessionState.LIVE:
            raise ValidationError(f"session is {session.state}, not LIVE")

        existing = session.recordings.order_by("-started_at").first()
        if existing:
            return Response(RecordingSerializer(existing).data)

        try:
            recording = capture.begin_recording(session)
        except Exception:
            logger.exception("recording failed to start for session %s", session.pk)
            return Response({"detail": "recording did not start"}, status=status.HTTP_202_ACCEPTED)
        return Response(RecordingSerializer(recording).data, status=status.HTTP_201_CREATED)


class SessionStageTokenView(_TeacherOwnedSessionView):
    """
    The teacher's seat in the *stage* room, not the broadcast room — see
    `media.teacher_stage_token` for why it's subscribe-only.
    """

    @transaction.atomic
    def post(self, request, session_id):
        session = self._load_as_teacher(session_id)
        if session.state != SessionState.LIVE:
            raise ValidationError(f"session is {session.state}, not LIVE")
        return Response(media.teacher_stage_token(session, request.user))


class SessionClassroomStageTokenView(ScopedAPIView):
    """
    A classroom's seat in the stage room, minted for a human sign-in (a school
    coordinator or principal) rather than a device certificate — the same
    `media.stage_token` a kiosk device would get via `deviceapi`, reached
    through the staff auth path instead so a school without enrolled hardware
    can still join the interactive stage from a browser.

    Deliberately not `SessionDetailView`-based: that view's reachability
    check walks the audience rule the same direction `SessionListView` does
    (see its docstring), which a school-scoped caller fails for a district or
    state rule even though their classroom was genuinely invited. Reachability
    here is the caller's own scope over the *classroom*, plus the classroom's
    actual invitation — never the session's audience rule.
    """

    @transaction.atomic
    def post(self, request, session_id):
        try:
            session = Session.objects.get(pk=session_id)
        except Session.DoesNotExist:
            raise NotFound("no such session")
        if session.state != SessionState.LIVE:
            raise ValidationError(f"session is {session.state}, not LIVE")

        classroom_id = request.data.get("classroom_id")
        if not classroom_id:
            raise ValidationError({"classroom_id": "required"})
        try:
            classroom = Classroom.objects.select_related("school").get(pk=classroom_id)
        except Classroom.DoesNotExist:
            raise NotFound("no such classroom")

        access.require_scope(request.user, classroom.school)
        if not session.invitations.filter(classroom=classroom).exists():
            raise PermissionDenied("classroom is not invited to this session")

        return Response(media.stage_token(session, classroom))


class SessionEngagementLogView(ScopedAPIView):
    """
    Path A telemetry (see ncg.insights.tasks' module docstring) — straight to
    ClickHouse, no outbox, no Postgres row at all. Deliberately lightweight
    next to the stage-token views above: no `select_for_update`, no
    transaction, because there is nothing here that has to commit atomically
    with anything else, and a dropped engagement event costs nothing a
    dropped attendance fact would.

    A caller either IS the session's teacher (their own chat message,
    `classroom_id` omitted) or has scope over an invited classroom (that
    classroom's chat message or raised hand) — the same two shapes the stage
    token views above already distinguish, checked the same two ways.
    """

    VALID_EVENT_TYPES = {"chat", "hand_raise"}

    def post(self, request, session_id):
        event_type = request.data.get("event_type")
        if event_type not in self.VALID_EVENT_TYPES:
            raise ValidationError({"event_type": f"must be one of {sorted(self.VALID_EVENT_TYPES)}"})

        try:
            session = Session.objects.get(pk=session_id)
        except Session.DoesNotExist:
            raise NotFound("no such session")

        classroom_id = request.data.get("classroom_id")
        if classroom_id:
            try:
                classroom = Classroom.objects.select_related("school").get(pk=classroom_id)
            except Classroom.DoesNotExist:
                raise NotFound("no such classroom")
            access.require_scope(request.user, classroom.school)
            if not session.invitations.filter(classroom=classroom).exists():
                raise PermissionDenied("classroom is not invited to this session")
        elif session.teacher_id != request.user.pk:
            raise PermissionDenied("only the presenting teacher may log an event with no classroom_id")

        # Best-effort: a telemetry write failing is not a reason to break the
        # chat/hand-raise feature it's silently observing.
        try:
            clickhouse.insert_engagement_event(session.pk, classroom_id, event_type)
        except Exception:
            logger.exception("engagement event failed to log for session %s", session.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SubjectListView(APIView):
    """
    A small, fixed reference list — not scoped, not paginated. There is no
    sense in which one state's subjects differ from another's, so unlike
    every other list in this file this one isn't a window onto something
    unbounded.
    """

    permission_classes = [IsAuthenticatedStaff]

    def get(self, request):
        return Response(SubjectSerializer(Subject.objects.order_by("name"), many=True).data)


class SessionInvitationsView(SessionDetailView):
    def get(self, request, session_id):
        session = self.load(session_id)
        qs = (
            session.invitations.select_related("classroom", "classroom__school")
            .order_by("classroom__school__name", "classroom__name")
        )
        limit = min(int(request.query_params.get("limit", 100)), 500)
        offset = int(request.query_params.get("offset", 0))
        return Response(
            {"count": qs.count(),
             "results": InvitationSerializer(qs[offset:offset + limit], many=True).data}
        )
