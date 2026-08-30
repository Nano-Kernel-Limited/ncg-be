from collections import Counter
from datetime import date

from django.db.models import Avg, Count, F, Q
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from ncg.access.models import RoleAssignment
from ncg.audit import api as audit
from ncg.audit.models import AuditLog
from ncg.capture.models import CaptureFrame, Recording
from ncg.classrooms.models import Classroom
from ncg.common.db import dashboard_db
from ncg.common.enums import CapturePhase, OrgUnitKind, Role, SessionState
from ncg.insights import clickhouse
from ncg.org import api as org
from ncg.org.models import OrgUnit
from ncg.scheduling.models import Session, SessionInvitation
from ncg.staff.models import TeacherProfile

from .base import ScopedAPIView

# ISO 639-1 -> display name, for the codes this deployment actually seeds.
# Deliberately not exhaustive — an unrecognised code renders as itself rather
# than guessing at a label for a language nobody's confirmed is in use.
LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "ml": "Malayalam", "or": "Odia", "pa": "Punjabi"}

# A drill-down request fans out into one ClickHouse round trip per row (see
# BreakdownView) — bounded here for the same reason TreeView paginates
# children instead of trusting a client to keep a list small.
BREAKDOWN_LIMIT = 50


class AttendanceSummaryView(ScopedAPIView):
    """
    Attendance for the current scope.

    Reported as COUNTS AND RETENTION, never as a percentage: there is no
    enrolment baseline, so any percentage would have a denominator nobody can
    vouch for.

    The headcount figures read ClickHouse's `fact_attendance` — the real
    analytics path, now that ncg.insights.clickhouse is wired — scoped to
    classroom ids resolved from Postgres first (invariant 2: no authorisation
    decision reads ClickHouse, so "which classrooms is this caller allowed to
    see" is answered here, in Django, and only the resulting id list crosses
    into the ClickHouse query as a plain filter). `argMax(headcount, version)`
    picks each row's latest value directly, without waiting on ClickHouse's
    background merge to collapse ReplacingMergeTree duplicates, so a
    correction is reflected the moment it is drained rather than after the
    next merge cycle.

    `sessions`, `review` and `retention_policy` stay on the Postgres replica —
    they describe live operational state (in-flight review queues, purge
    status) that Postgres, not the derived fact store, is authoritative for.
    """

    def get(self, request):
        node = self.scope_node()
        schools = org.schools_in(node)
        classroom_ids = list(
            Classroom.objects.using(dashboard_db())
            .filter(school__in=schools)
            .values_list("id", flat=True)
        )

        attendance = self._attendance_facts(classroom_ids)
        hours = self._hours_facts(classroom_ids)

        frames = CaptureFrame.objects.using(dashboard_db()).filter(
            classroom__school__in=schools
        )
        confidence_by_phase = {
            phase: frames.filter(capture_event__phase=phase).aggregate(
                mean_confidence=Avg("confidence"),
            )
            for phase in (CapturePhase.START, CapturePhase.END)
        }

        sessions = Session.objects.using(dashboard_db()).filter(
            audience_rules__scope_node__in=org.subtree(node)
        ).distinct()

        review = frames.aggregate(
            pending=Count("id", filter=Q(review_state=CaptureFrame.Review.PENDING)),
            confirmed=Count("id", filter=Q(review_state=CaptureFrame.Review.CONFIRMED)),
            corrected=Count("id", filter=Q(review_state=CaptureFrame.Review.CORRECTED)),
        )

        return Response(
            {
                "source": "clickhouse",
                "note": "Attendance reads fact_attendance. Sessions/review/retention stay on Postgres.",
                "scope": {"id": node.pk, "name": node.name, "kind": node.kind},
                "sessions": {
                    "total": sessions.count(),
                    "ended": sessions.filter(state=SessionState.ENDED).count(),
                    "live": sessions.filter(state=SessionState.LIVE).count(),
                    "scheduled": sessions.filter(state=SessionState.SCHEDULED).count(),
                },
                "attendance": attendance,
                "hours": hours,
                "detection": {
                    "mean_confidence_start": confidence_by_phase[CapturePhase.START]["mean_confidence"],
                    "mean_confidence_end": confidence_by_phase[CapturePhase.END]["mean_confidence"],
                },
                "review": review,
                "retention_policy": {
                    "purged": frames.filter(purged_at__isnull=False).count(),
                    "held": frames.filter(purged_at__isnull=True,
                                          object_key__isnull=False).count(),
                },
            }
        )

    def _attendance_facts(self, classroom_ids):
        empty = {
            "headcount_start": 0, "headcount_end": 0, "retention_delta": 0,
            "frames_start": 0, "frames_end": 0,
        }
        if not classroom_ids:
            return empty

        rows = clickhouse.query(
            """
            SELECT phase, sum(headcount) AS headcount, count() AS frames
            FROM (
                SELECT session_id, classroom_id, phase, argMax(headcount, version) AS headcount
                FROM fact_attendance
                WHERE classroom_id IN {classroom_ids:Array(UInt64)}
                GROUP BY session_id, classroom_id, phase
            )
            GROUP BY phase
            """,
            params={"classroom_ids": classroom_ids},
        ).result_rows

        by_phase = {phase: {"headcount": 0, "frames": 0} for phase in (CapturePhase.START, CapturePhase.END)}
        for phase, headcount, frames in rows:
            if phase in by_phase:
                by_phase[phase] = {"headcount": headcount, "frames": frames}

        start = by_phase[CapturePhase.START]
        end = by_phase[CapturePhase.END]
        return {
            "headcount_start": start["headcount"],
            "headcount_end": end["headcount"],
            # Retention, not a rate. Negative means pupils left.
            "retention_delta": end["headcount"] - start["headcount"],
            "frames_start": start["frames"],
            "frames_end": end["frames"],
        }

    def _hours_facts(self, classroom_ids):
        """
        "How many hours did class run" for classrooms in scope — summed
        across every classroom a broadcast reached, so one hour taught to
        five classrooms counts as five classroom-hours. That is deliberately
        NOT the same number as "how many hours did the teacher spend live"
        (one session-hour regardless of audience size) — see BreakdownView's
        per-teacher rows for that figure.
        """
        empty = {"classroom_hours": 0.0, "sessions_completed": 0}
        if not classroom_ids:
            return empty

        # No GROUP BY, so ClickHouse always returns exactly one row here —
        # sum()/count() over an empty set are 0, never absent.
        [(total_seconds, sessions)] = clickhouse.query(
            """
            SELECT sum(duration_seconds) AS total_seconds, count(DISTINCT session_id) AS sessions
            FROM (
                SELECT session_id, classroom_id, argMax(duration_seconds, version) AS duration_seconds
                FROM fact_session_classroom
                WHERE classroom_id IN {classroom_ids:Array(UInt64)}
                GROUP BY session_id, classroom_id
            )
            """,
            params={"classroom_ids": classroom_ids},
        ).result_rows

        return {
            "classroom_hours": round((total_seconds or 0) / 3600, 1),
            "sessions_completed": sessions or 0,
        }


class BreakdownView(ScopedAPIView):
    """
    One ranked row per drill-down target below the caller's scope — the
    executable form of "superadmin sees every state below, a state incharge
    sees districts/schools below, a principal sees teachers in their school."

    No role branching here at all: the SAME query shape serves every role,
    because `scope_node()` already resolves to exactly the node a role's
    RoleAssignment anchors it to (see ROLE_SCOPE_KIND) — a SCHOOL-scoped node
    breaks down by teacher, anything else breaks down by its immediate
    OrgUnit children. A teacher has no children to drill into and never
    reaches this view with a school-shaped result.

    Phase 1 shortcut, clearly marked like AttendanceSummaryView's: each row
    is one ClickHouse round trip (two queries — attendance, hours) rather
    than a single grouped query across all rows at once, capped at
    BREAKDOWN_LIMIT for the same reason TreeView paginates children. Fine at
    pilot scale; revisit (a per-row dictGet-based GROUP BY) if a scope ever
    has enough direct children for this to matter.
    """

    def get(self, request):
        node = self.scope_node()

        if node.kind == OrgUnitKind.SCHOOL:
            rows = self._teacher_rows(node)
            dimension = "teacher"
        else:
            rows = self._child_rows(node)
            dimension = "org_unit"

        return Response({
            "scope": {"id": node.pk, "name": node.name, "kind": node.kind},
            "dimension": dimension,
            "rows": rows,
        })

    def _child_rows(self, node):
        children = list(
            OrgUnit.objects.using(dashboard_db())
            .filter(parent=node, active=True)
            .order_by("kind", "name")[:BREAKDOWN_LIMIT]
        )
        rows = []
        for child in children:
            classroom_ids = list(
                Classroom.objects.using(dashboard_db())
                .filter(school__in=org.schools_in(child))
                .values_list("id", flat=True)
            )
            attendance = AttendanceSummaryView()._attendance_facts(classroom_ids)
            hours = AttendanceSummaryView()._hours_facts(classroom_ids)
            rows.append({
                "id": child.pk, "name": child.name, "kind": child.kind,
                "classroom_hours": hours["classroom_hours"],
                "sessions_completed": hours["sessions_completed"],
                "headcount_end": attendance["headcount_end"],
                "retention_delta": attendance["retention_delta"],
            })
        rows.sort(key=lambda r: r["classroom_hours"], reverse=True)
        return rows

    def _teacher_rows(self, node):
        classroom_ids = list(
            Classroom.objects.using(dashboard_db())
            .filter(school=node)
            .values_list("id", flat=True)
        )
        teachers = {
            ra.user_id: f"{ra.user.first_name} {ra.user.last_name}".strip() or ra.user.username
            for ra in RoleAssignment.objects.using(dashboard_db())
            .filter(scope_node=node, role=Role.TEACHER, revoked_at__isnull=True)
            .select_related("user")[:BREAKDOWN_LIMIT]
        }
        if not teachers or not classroom_ids:
            return []

        hours_by_teacher = {}
        for teacher_id, total_seconds, sessions in clickhouse.query(
            """
            SELECT teacher_id, sum(duration_seconds) AS total_seconds, count(DISTINCT session_id) AS sessions
            FROM (
                SELECT session_id, classroom_id, teacher_id,
                       argMax(duration_seconds, version) AS duration_seconds
                FROM fact_session_classroom
                WHERE classroom_id IN {classroom_ids:Array(UInt64)}
                GROUP BY session_id, classroom_id, teacher_id
            )
            GROUP BY teacher_id
            """,
            params={"classroom_ids": classroom_ids},
        ).result_rows:
            hours_by_teacher[teacher_id] = {
                "classroom_hours": round(total_seconds / 3600, 1),
                "sessions_completed": sessions,
            }

        attendance_by_teacher = {}
        for teacher_id, phase, headcount in clickhouse.query(
            """
            SELECT dictGet('dict_session', 'teacher_id', session_id) AS teacher_id, phase, sum(headcount) AS headcount
            FROM (
                SELECT session_id, classroom_id, phase, argMax(headcount, version) AS headcount
                FROM fact_attendance
                WHERE classroom_id IN {classroom_ids:Array(UInt64)}
                GROUP BY session_id, classroom_id, phase
            )
            GROUP BY teacher_id, phase
            """,
            params={"classroom_ids": classroom_ids},
        ).result_rows:
            attendance_by_teacher.setdefault(teacher_id, {})[phase] = headcount

        rows = []
        for teacher_id, name in teachers.items():
            hrs = hours_by_teacher.get(teacher_id, {"classroom_hours": 0.0, "sessions_completed": 0})
            att = attendance_by_teacher.get(teacher_id, {})
            start, end = att.get(CapturePhase.START, 0), att.get(CapturePhase.END, 0)
            rows.append({
                "id": teacher_id, "name": name, "kind": "TEACHER",
                "classroom_hours": hrs["classroom_hours"],
                "sessions_completed": hrs["sessions_completed"],
                "headcount_end": end,
                "retention_delta": end - start,
            })
        rows.sort(key=lambda r: r["classroom_hours"], reverse=True)
        return rows


class RecordingCompletionView(ScopedAPIView):
    """
    Started vs. completed recordings for sessions in scope.

    "Completed" means `ended_at` is set — `finish_recording` (ncg.capture.api)
    only sets it on confirmed EGRESS_COMPLETE. A recording that failed or
    aborted looks identical here to one still mid-session: there is no
    separate FAILED state recorded anywhere, so "incomplete" is reported as
    exactly that rather than invented as "failed."
    """

    def get(self, request):
        node = self.scope_node()
        sessions = Session.objects.using(dashboard_db()).filter(
            audience_rules__scope_node__in=org.subtree(node)
        ).distinct()
        recordings = Recording.objects.using(dashboard_db()).filter(session__in=sessions)
        started = recordings.count()
        completed = recordings.filter(ended_at__isnull=False).count()

        return Response({
            "scope": {"id": node.pk, "name": node.name, "kind": node.kind},
            "started": started,
            "completed": completed,
            "incomplete": started - completed,
        })


class NoShowView(ScopedAPIView):
    """
    Invited classrooms that never produced a capture frame for a session,
    against those that did — only for sessions that actually ENDED, since a
    still-scheduled or still-live session hasn't had its chance yet.
    """

    def get(self, request):
        node = self.scope_node()
        classroom_ids = list(
            Classroom.objects.using(dashboard_db())
            .filter(school__in=org.schools_in(node))
            .values_list("id", flat=True)
        )
        ended_sessions = Session.objects.using(dashboard_db()).filter(
            audience_rules__scope_node__in=org.subtree(node), state=SessionState.ENDED
        ).distinct()

        invited_pairs = set(
            SessionInvitation.objects.using(dashboard_db())
            .filter(session__in=ended_sessions, classroom_id__in=classroom_ids)
            .values_list("session_id", "classroom_id")
        )
        attended_pairs = set(
            CaptureFrame.objects.using(dashboard_db())
            .filter(capture_event__session__in=ended_sessions, classroom_id__in=classroom_ids)
            .values_list("capture_event__session_id", "classroom_id")
        )

        return Response({
            "scope": {"id": node.pk, "name": node.name, "kind": node.kind},
            "invited": len(invited_pairs),
            "attended": len(invited_pairs & attended_pairs),
            "no_show": len(invited_pairs - attended_pairs),
        })


class TeacherCompositionView(ScopedAPIView):
    """
    Headcount of teachers in scope, by language and by subject.

    "In scope" means an active TEACHER role assignment anchored at a school
    in scope — teachers are always SCHOOL-scoped (see ROLE_SCOPE_KIND), so
    this walks the same schools_in(node) every other report here does.

    Both breakdowns double-count teachers on purpose: a teacher who speaks
    two languages or teaches two subjects appears in both rows, so the sum
    of counts exceeds the teacher total — that's the shape of the data, not
    a bug, and no percentage is computed against it for exactly that reason.
    """

    def get(self, request):
        node = self.scope_node()
        teacher_user_ids = list(
            RoleAssignment.objects.using(dashboard_db())
            .filter(role=Role.TEACHER, scope_node__in=org.schools_in(node), revoked_at__isnull=True)
            .values_list("user_id", flat=True)
            .distinct()
        )
        profiles = TeacherProfile.objects.using(dashboard_db()).filter(user_id__in=teacher_user_ids)

        language_counts = Counter()
        for languages in profiles.values_list("languages", flat=True):
            language_counts.update(languages or [])

        by_subject = list(
            profiles.exclude(subjects__isnull=True)
            .values(code=F("subjects__code"), name=F("subjects__name"))
            .annotate(count=Count("user_id", distinct=True))
            .order_by("-count")
        )

        return Response({
            "scope": {"id": node.pk, "name": node.name, "kind": node.kind},
            "total_teachers": len(teacher_user_ids),
            "by_language": [
                {"code": code, "name": LANGUAGE_NAMES.get(code, code), "count": count}
                for code, count in language_counts.most_common()
            ],
            "by_subject": by_subject,
        })


class PunctualityView(ScopedAPIView):
    """
    How late a session actually goes live against its schedule — only for
    sessions that actually started; one still SCHEDULED hasn't had a chance
    to be on time or late yet.
    """

    ON_TIME_MINUTES = 5
    LATE_MINUTES = 15

    def get(self, request):
        node = self.scope_node()
        pairs = Session.objects.using(dashboard_db()).filter(
            audience_rules__scope_node__in=org.subtree(node), started_at__isnull=False
        ).distinct().values_list("scheduled_start", "started_at")

        delays = [(started - scheduled).total_seconds() / 60 for scheduled, started in pairs]
        on_time = sum(1 for d in delays if d <= self.ON_TIME_MINUTES)
        late_moderate = sum(1 for d in delays if self.ON_TIME_MINUTES < d <= self.LATE_MINUTES)
        late_severe = sum(1 for d in delays if d > self.LATE_MINUTES)

        return Response({
            "scope": {"id": node.pk, "name": node.name, "kind": node.kind},
            "sessions_started": len(delays),
            "on_time": on_time,
            "late_5_to_15_min": late_moderate,
            "late_over_15_min": late_severe,
            "average_delay_minutes": round(sum(delays) / len(delays), 1) if delays else None,
        })


class AttendanceTrendView(ScopedAPIView):
    """
    Retention over time rather than a single current snapshot — reads
    `attendance_daily_rollup` directly (see ncg.insights.schema), grouped by
    the SESSION's calendar date, not the date a correction happened to be
    typed in.

    `from`/`to` (ISO dates, either or both optional) narrow the window — for
    a report page where someone picks a range and hits Apply, not for a
    fixed lookback, since there's no single "last N days" every scope cares
    about equally.
    """

    def get(self, request):
        node = self.scope_node()
        school_ids = list(org.schools_in(node).values_list("id", flat=True))
        scope = {"id": node.pk, "name": node.name, "kind": node.kind}
        if not school_ids:
            return Response({"scope": scope, "days": []})

        conditions = ["school_id IN {school_ids:Array(UInt64)}"]
        params = {"school_ids": school_ids}
        for param_name, clause in (("from", "date >= {date_from:Date}"), ("to", "date <= {date_to:Date}")):
            raw = request.query_params.get(param_name)
            if not raw:
                continue
            try:
                date.fromisoformat(raw)
            except ValueError:
                raise ValidationError({param_name: "must be an ISO date (YYYY-MM-DD)"})
            params["date_from" if param_name == "from" else "date_to"] = raw
            conditions.append(clause)

        rows = clickhouse.query(
            f"""
            SELECT date, sum(headcount_start) AS hs, sum(headcount_end) AS he
            FROM attendance_daily_rollup
            WHERE {' AND '.join(conditions)}
            GROUP BY date
            ORDER BY date
            """,
            params=params,
        ).result_rows

        return Response({
            "scope": scope,
            "days": [
                {"date": str(date), "headcount_start": hs, "headcount_end": he, "retention_delta": he - hs}
                for date, hs, he in rows
            ],
        })


class CorrectionsView(ScopedAPIView):
    """
    Correction volume for scope, and how far off the average correction was
    — both read from the audit log, the only place `before`/`after`
    headcounts are recorded together (CaptureFrame overwrites `headcount` in
    place on correction, so Postgres itself keeps no history of what it used
    to say).
    """

    def get(self, request):
        node = self.scope_node()
        school_ids = list(org.schools_in(node).values_list("id", flat=True))
        rows = AuditLog.objects.using(dashboard_db()).filter(
            action=audit.HEADCOUNT_CORRECTED, scope_node_id__in=school_ids
        )
        deltas = [
            abs(detail["after"] - detail["before"])
            for detail in rows.values_list("detail", flat=True)
            if "before" in detail and "after" in detail
        ]

        return Response({
            "scope": {"id": node.pk, "name": node.name, "kind": node.kind},
            "corrections_count": rows.count(),
            "average_correction_delta": round(sum(deltas) / len(deltas), 1) if deltas else None,
        })


class CoverageView(ScopedAPIView):
    """
    Where teaching hours actually go — by subject and by grade — for scope.

    Reads `fact_session_classroom` the same way BreakdownView's per-teacher
    rows do, just grouped along a different axis. Subject names resolve
    through `dictGet` against `dict_subject` rather than a second Postgres
    round trip, the same reasoning as every other label in this file:
    renaming a subject updates every historical report at once.
    """

    def get(self, request):
        node = self.scope_node()
        scope = {"id": node.pk, "name": node.name, "kind": node.kind}
        classroom_ids = list(
            Classroom.objects.using(dashboard_db())
            .filter(school__in=org.schools_in(node))
            .values_list("id", flat=True)
        )
        if not classroom_ids:
            return Response({"scope": scope, "by_subject": [], "by_grade": []})

        by_subject = [
            {"code": code, "name": name, "classroom_hours": round(seconds / 3600, 1), "sessions_completed": sessions}
            for code, name, seconds, sessions in clickhouse.query(
                """
                SELECT dictGet('dict_subject', 'code', subject_id) AS code,
                       dictGet('dict_subject', 'name', subject_id) AS name,
                       sum(duration_seconds) AS total_seconds,
                       count(DISTINCT session_id) AS sessions
                FROM (
                    SELECT session_id, classroom_id, subject_id,
                           argMax(duration_seconds, version) AS duration_seconds
                    FROM fact_session_classroom
                    WHERE classroom_id IN {classroom_ids:Array(UInt64)}
                    GROUP BY session_id, classroom_id, subject_id
                )
                GROUP BY subject_id
                ORDER BY total_seconds DESC
                """,
                params={"classroom_ids": classroom_ids},
            ).result_rows
        ]

        by_grade = [
            {"grade": grade, "classroom_hours": round(seconds / 3600, 1), "sessions_completed": sessions}
            for grade, seconds, sessions in clickhouse.query(
                """
                SELECT grade, sum(duration_seconds) AS total_seconds, count(DISTINCT session_id) AS sessions
                FROM (
                    SELECT session_id, classroom_id, grade,
                           argMax(duration_seconds, version) AS duration_seconds
                    FROM fact_session_classroom
                    WHERE classroom_id IN {classroom_ids:Array(UInt64)}
                    GROUP BY session_id, classroom_id, grade
                )
                GROUP BY grade
                ORDER BY grade ASC
                """,
                params={"classroom_ids": classroom_ids},
            ).result_rows
        ]

        return Response({"scope": scope, "by_subject": by_subject, "by_grade": by_grade})


class EngagementView(ScopedAPIView):
    """
    Chat and raised-hand volume for sessions in scope — Path A telemetry
    (`ncg.insights.clickhouse.insert_engagement_event`), the one report on
    this page not fed by the outbox at all. Scoped by SESSION, not by
    classroom: a teacher's own chat message (`classroom_id = 0`) belongs to
    the session, not to any one classroom, so classroom-scoping it the way
    attendance/hours are would silently drop it.
    """

    def get(self, request):
        node = self.scope_node()
        scope = {"id": node.pk, "name": node.name, "kind": node.kind}
        session_ids = list(
            Session.objects.using(dashboard_db())
            .filter(audience_rules__scope_node__in=org.subtree(node))
            .distinct()
            .values_list("id", flat=True)
        )
        if not session_ids:
            return Response({
                "scope": scope, "sessions_total": 0, "sessions_with_engagement": 0,
                "chat_messages": 0, "hand_raises": 0,
            })

        counts = dict(clickhouse.query(
            """
            SELECT event_type, count() AS n
            FROM telemetry_engagement
            WHERE session_id IN {session_ids:Array(UInt64)}
            GROUP BY event_type
            """,
            params={"session_ids": session_ids},
        ).result_rows)

        [(engaged_sessions,)] = clickhouse.query(
            """
            SELECT count(DISTINCT session_id)
            FROM telemetry_engagement
            WHERE session_id IN {session_ids:Array(UInt64)}
            """,
            params={"session_ids": session_ids},
        ).result_rows

        return Response({
            "scope": scope,
            "sessions_total": len(session_ids),
            "sessions_with_engagement": engaged_sessions,
            "chat_messages": counts.get("chat", 0),
            "hand_raises": counts.get("hand_raise", 0),
        })
