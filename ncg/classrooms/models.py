from django.db import models

from ncg.common.models import TimeStampedModel
from ncg.org.models import OrgUnit


class Classroom(TimeStampedModel):
    """
    The endpoint of the whole system: a room, not a student.

    No enrolment baseline exists, so `nominal_strength` is optional and is never
    used as a denominator. Attendance is reported as counts and retention, never
    as a percentage of an enrolment figure nobody can vouch for.
    """

    school = models.ForeignKey(OrgUnit, on_delete=models.PROTECT, related_name="classrooms")
    name = models.CharField(max_length=64, help_text="e.g. '7-B'")
    grade = models.PositiveSmallIntegerField(db_index=True)
    section = models.CharField(max_length=8, blank=True)
    nominal_strength = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Indicative only — never a denominator"
    )
    active = models.BooleanField(default=True)

    class Meta:
        db_table = "classroom"
        constraints = [
            models.UniqueConstraint(fields=["school", "name"], name="classroom_unique_per_school")
        ]
        indexes = [models.Index(fields=["school", "grade", "active"])]

    def __str__(self):
        return f"{self.school.name} / {self.name}"
