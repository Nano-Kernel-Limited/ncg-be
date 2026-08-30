"""
Public surface of ncg.outbox.

`enqueue` must be called inside the same transaction as the fact it describes.
It is deliberately not a Celery task: a task is dispatched outside the
transaction and would be exactly the dual-write this table exists to prevent.
"""

from .models import OutboxRecord

ATTENDANCE = "attendance"
CAPTURE = "capture"
SESSION_COMPLETED = "session.completed"


def enqueue(topic, dedup_key, payload, version=0):
    return OutboxRecord.objects.create(
        topic=topic,
        dedup_key=str(dedup_key),
        payload=payload,
        version=version,
    )
