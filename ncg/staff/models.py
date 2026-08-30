from django.conf import settings
from django.db import models

from ncg.common.models import TimeStampedModel


class Subject(models.Model):
    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=128)

    class Meta:
        db_table = "subject"

    def __str__(self):
        return self.name


class TeacherProfile(TimeStampedModel):
    """
    What a teacher can be scheduled for. Separate from AppUser because most
    staff are not teachers and because scheduling reads these three lists on
    every audience expansion.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="teacher_profile"
    )
    subjects = models.ManyToManyField(Subject, related_name="teachers")
    grades = models.JSONField(default=list, help_text="e.g. [6, 7, 8]")
    languages = models.JSONField(default=list, help_text="ISO codes, e.g. ['hi', 'en']")
    employee_code = models.CharField(max_length=32, blank=True, db_index=True)

    class Meta:
        db_table = "teacher_profile"

    def __str__(self):
        return f"Teacher: {self.user}"
