"""
Public surface of ncg.scheduling.

`expand_audience` is the operation that decided the architecture. It joins the
session's audience rules to the org tree to the classroom table, in one
transaction, over up to six figures of rows. Across a service boundary it is a
fan-out HTTP join with no transaction around it; here it is a bulk insert.
"""

from django.db import transaction

from ncg.classrooms import api as classrooms
from ncg.common.enums import SessionState

from .models import Session, SessionAudience, SessionInvitation  # noqa: F401

BATCH = 5000


@transaction.atomic
def expand_audience(session):
    """
    Re-expand a session's rules into concrete invitations. Idempotent: safe to
    run again after a school is onboarded, and safe to run twice.
    """
    existing = set(
        SessionInvitation.objects.filter(session=session).values_list("classroom_id", flat=True)
    )

    pending = []
    created = 0
    for rule in session.audience_rules.select_related("scope_node"):
        qs = classrooms.in_scope(rule.scope_node, grade=rule.grade or session.grade)
        for classroom_id in qs.values_list("id", flat=True).iterator(chunk_size=BATCH):
            if classroom_id in existing:
                continue
            existing.add(classroom_id)
            pending.append(SessionInvitation(session=session, classroom_id=classroom_id))
            if len(pending) >= BATCH:
                SessionInvitation.objects.bulk_create(pending, ignore_conflicts=True)
                created += len(pending)
                pending = []

    if pending:
        SessionInvitation.objects.bulk_create(pending, ignore_conflicts=True)
        created += len(pending)
    return created


def live_sessions_for(classroom):
    return Session.objects.filter(
        invitations__classroom=classroom, state=SessionState.LIVE
    )
