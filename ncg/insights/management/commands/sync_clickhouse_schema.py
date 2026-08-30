from django.core.management.base import BaseCommand

from ncg.insights import clickhouse
from ncg.insights.schema import ensure_schema


class Command(BaseCommand):
    help = (
        "Create (or confirm) the ClickHouse fact tables, dictionaries and "
        "rollup views. Every statement is CREATE ... IF NOT EXISTS, so this "
        "is safe to run on every deploy — including against a volume that "
        "make rebuild-facts just dropped."
    )

    def handle(self, *args, **options):
        ensure_schema(clickhouse.client())
        self.stdout.write(self.style.SUCCESS("ClickHouse schema is up to date"))
