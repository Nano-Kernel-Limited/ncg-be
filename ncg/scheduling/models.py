from django.conf import settings
from django.db import models

from ncg.classrooms.models import Classroom
from ncg.common.enums import SessionState
from ncg.common.models import TimeStampedModel, VersionedModel
from ncg.org.models import OrgUnit
from ncg.staff.models import Subject


class Session(VersionedModel):
    """
    One teacher broadcasting to many classrooms. The teacher is the publisher;
    the classrooms are an audience, not participants with accounts.
    """

    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sessions"
    )
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="sessions")
    grade = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=255)

    scheduled_start = models.DateTimeField(db_index=True)
    scheduled_end = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    state = models.CharField(
        max_length=16, choices=SessionState.choices, default=SessionState.SCHEDULED, db_index=True
    )
    room_name = models.CharField(max_length=128, blank=True, help_text="LiveKit room")

    class Meta:
        db_table = "session"
        indexes = [models.Index(fields=["state", "scheduled_start"])]

    def __str__(self):
        return f"{self.title} ({self.scheduled_start:%Y-%m-%d %H:%M})"


class SessionAudience(TimeStampedModel):
    """
    The RULE, not the result: 'grade 7, these four districts'.

    Kept separate from the expanded invitations so that the intent survives.
    A school onboarded after scheduling but before the lesson is picked up by
    re-expansion; if only the expanded list were stored, it would be invisible.
    """

    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="audience_rules")
    scope_node = models.ForeignKey(OrgUnit, on_delete=models.PROTECT, related_name="+")
    grade = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        db_table = "session_audience"


class SessionInvitation(TimeStampedModel):
    """
    The expanded result: one row per classroom. At state scope this is hundreds
    of thousands of rows per session, which is why expansion is a bulk insert
    inside one transaction and never a per-classroom API call.
    """

    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="invitations")
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name="invitations")

    joined_at = models.DateTimeField(null=True, blank=True)
    left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "session_invitation"
        constraints = [
            models.UniqueConstraint(
                fields=["session", "classroom"], name="one_invitation_per_classroom"
            )
        ]
        indexes = [models.Index(fields=["classroom", "session"])]
