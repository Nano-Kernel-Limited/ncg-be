"""
The three ingest paths, as scheduled work.

  Path A  telemetry -> ClickHouse async_insert, never touches Postgres
  Path B  business facts -> outbox, drained here in idempotent batches
  Path C  dimensions -> ClickHouse dictionaries pulling from Postgres views

There is no Kafka. None of the three needs durable multi-consumer replay, and an
unused broker is still a stateful system to run, back up and upgrade.
"""

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from ncg.outbox.models import OutboxRecord

from . import clickhouse

DRAIN_BATCH = 2000

# Which outbox topic lands in which fact table, and how its payload maps to
# that table's columns. `outbox.CAPTURE` is declared as a topic but nothing
# enqueues it yet — a row on it arrives here only once a producer exists, and
# `insert_facts` below fails loudly on an unrecognised topic rather than
# silently dropping it.
_FACT_TABLES = {
    "attendance": (
        "fact_attendance",
        ("session_id", "classroom_id", "phase", "headcount", "method"),
    ),
    "session.completed": (
        "fact_session_classroom",
        ("session_id", "classroom_id", "teacher_id", "subject_id", "grade", "duration_seconds"),
    ),
}


@shared_task
def drain_outbox():
    """
    Path B. Batches are keyed on (dedup_key, version) so a retry is harmless —
    ReplacingMergeTree(version) keeps the highest version and discards the rest.
    """
    with transaction.atomic():
        rows = list(
            OutboxRecord.objects.select_for_update(skip_locked=True)
            .filter(status=OutboxRecord.Status.PENDING)
            .order_by("id")[:DRAIN_BATCH]
        )
        if not rows:
            return 0
        insert_facts(rows)
        OutboxRecord.objects.filter(pk__in=[r.pk for r in rows]).update(
            status=OutboxRecord.Status.SENT, sent_at=timezone.now()
        )
    return len(rows)


def insert_facts(rows):
    by_topic = {}
    for row in rows:
        by_topic.setdefault(row.topic, []).append(row)

    for topic, topic_rows in by_topic.items():
        if topic not in _FACT_TABLES:
            raise ValueError(
                f"outbox topic {topic!r} has no fact table wired in ncg.insights.tasks"
            )
        table, payload_columns = _FACT_TABLES[topic]
        data = [
            [*(row.payload[col] for col in payload_columns), row.dedup_key, row.version]
            for row in topic_rows
        ]
        clickhouse.client().insert(table, data, column_names=[*payload_columns, "dedup_key", "version"])


@shared_task
def refresh_dictionaries():
    """Path C. Configuration, not code — this only asks ClickHouse to reload."""
    for name in clickhouse.DICTIONARIES:
        clickhouse.client().command(f"SYSTEM RELOAD DICTIONARY {name}")


@shared_task
def refresh_attendance_rollups():
    """
    Attendance rollups are computed by SCHEDULED REFRESH with argMax(..., version),
    never by an incremental materialised view.

    An incremental view fires per insert and knows nothing about ReplacingMergeTree
    deduplication, so a late correction would be counted IN ADDITION to the figure
    it replaces and the rollup would drift silently from the fact table. Incremental
    views are permitted only over append-only telemetry, where every row is final.

    ClickHouse's own `REFRESH EVERY 5 MINUTE` on the view (see `ncg.insights.schema`)
    does this on its own schedule; this task just lets `make rebuild-facts` and any
    other on-demand caller ask for it sooner, e.g. right after a `drain_outbox` batch.
    """
    clickhouse.client().command("SYSTEM REFRESH VIEW attendance_daily_rollup_mv")
