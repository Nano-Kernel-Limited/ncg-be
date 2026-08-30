from django.db import models


class OutboxRecord(models.Model):
    """
    Path B of the analytics data plane.

    A business fact and its outbox row are written in the SAME transaction, so
    ClickHouse can never hold an attendance figure Postgres does not have, and a
    failed drain retries instead of losing the row. Dual-writing from
    application code would be simpler to type and impossible to reconcile after
    the first partial failure.
    """

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"

    topic = models.CharField(max_length=64, db_index=True)
    # Idempotency key for the ClickHouse batch, e.g. (session_id, classroom_id).
    dedup_key = models.CharField(max_length=128, db_index=True)
    version = models.BigIntegerField(default=0)
    payload = models.JSONField()

    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "outbox"
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="outbox_pending_idx",
                condition=models.Q(status="PENDING"),
            )
        ]
