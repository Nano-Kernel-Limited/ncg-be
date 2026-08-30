from django.core.management.base import BaseCommand

from ncg.capture.tasks import purge_expired_frames


class Command(BaseCommand):
    help = "Run the retention sweep once, synchronously. Also scheduled on beat."

    def handle(self, *args, **options):
        purged = purge_expired_frames()
        self.stdout.write(self.style.SUCCESS(f"purged {purged} frames"))
