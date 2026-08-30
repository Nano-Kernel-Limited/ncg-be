from django.db import models

from ncg.classrooms.models import Classroom
from ncg.common.models import TimeStampedModel
from ncg.identity.models import DeviceCredential


class Device(TimeStampedModel):
    """
    One shared device per classroom, third-party supplied and maintained.

    `vendor` exists so that fleet failures can be attributed to the supplier
    that installed them — the supply contract is enforced on capture success
    rate, and without attribution that metric has nobody to point at.
    """

    class Status(models.TextChoices):
        ENROLLED = "ENROLLED", "Enrolled"
        SUSPENDED = "SUSPENDED", "Suspended"
        RETIRED = "RETIRED", "Retired"

    classroom = models.OneToOneField(
        Classroom, on_delete=models.PROTECT, related_name="device"
    )
    credential = models.OneToOneField(
        DeviceCredential, on_delete=models.PROTECT, related_name="device"
    )
    serial = models.CharField(max_length=64, unique=True)
    vendor = models.CharField(max_length=64, db_index=True)
    model_name = models.CharField(max_length=64, blank=True)
    app_version = models.CharField(max_length=32, blank=True)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ENROLLED)
    enrolled_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = "device"
        indexes = [models.Index(fields=["vendor", "status"])]

    def __str__(self):
        return f"{self.serial} @ {self.classroom}"
