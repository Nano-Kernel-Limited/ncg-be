from django.core.management.base import BaseCommand

from ncg.audit.api import verify_chain


class Command(BaseCommand):
    help = "Verify the audit hash chain. Exit code 1 if a break is found."

    def add_arguments(self, parser):
        parser.add_argument("--from-id", type=int, default=0)
        parser.add_argument("--limit", type=int, default=None)

    def handle(self, *args, **options):
        broken_at = verify_chain(options["from_id"], options["limit"])
        if broken_at is None:
            self.stdout.write(self.style.SUCCESS("audit chain intact"))
            return
        raise SystemExit(f"audit chain broken at id={broken_at}")
