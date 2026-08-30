from django.core.management.base import BaseCommand

from ncg.insights import clickhouse
from ncg.insights.schema import ensure_schema
from ncg.insights.tasks import insert_facts, refresh_attendance_rollups, refresh_dictionaries
from ncg.outbox.models import OutboxRecord

BATCH = 2000


class Command(BaseCommand):
    """
    Invariant 4, executable: ClickHouse can be dropped entirely and replayed.

    Deliberately not `drain_outbox` run twice — that task only ever looks at
    PENDING rows, which is correct for steady-state draining but wrong here.
    After a drop there is nothing in ClickHouse for an already-SENT row to
    have reached, so a real rebuild replays the FULL outbox history, sent
    rows included, in insertion order (ReplacingMergeTree(version) settles
    which one wins).
    """

    help = "Replay the full outbox history into ClickHouse and refresh dictionaries/rollups."

    def handle(self, *args, **options):
        ensure_schema(clickhouse.client())

        total = 0
        batch = []
        for row in OutboxRecord.objects.order_by("id").iterator():
            batch.append(row)
            if len(batch) >= BATCH:
                insert_facts(batch)
                total += len(batch)
                batch = []
        if batch:
            insert_facts(batch)
            total += len(batch)

        refresh_dictionaries()
        refresh_attendance_rollups()
        self.stdout.write(self.style.SUCCESS(f"replayed {total} outbox rows"))
