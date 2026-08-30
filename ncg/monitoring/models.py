from django.db import models


class DeviceStatusHistory(models.Model):
    """
    Fleet health, in TimescaleDB (see core/routers.py).

    Heartbeats are reported during session windows plus one daily check-in, not
    continuously — roughly 100M rows a day at full national scale. This cannot
    share a write path with scheduling, which is the whole reason for the second
    database.

    No foreign keys: this table is written from a different database and must
    never be joined to the system of record in a query.
    """

    ts = models.DateTimeField(db_index=True)
    device_id = models.BigIntegerField(db_index=True)
    classroom_id = models.BigIntegerField()
    school_id = models.BigIntegerField(db_index=True)
    state_id = models.IntegerField(db_index=True)

    vendor = models.CharField(max_length=64)
    app_version = models.CharField(max_length=32)
    camera_status = models.CharField(max_length=16)
    downlink_kbps = models.PositiveIntegerField()
    online = models.BooleanField()

    class Meta:
        db_table = "device_status_history"
        managed = True
        indexes = [models.Index(fields=["state_id", "school_id", "ts"])]
