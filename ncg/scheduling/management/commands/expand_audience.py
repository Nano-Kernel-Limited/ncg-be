from django.core.management.base import BaseCommand

from ncg.scheduling.api import expand_audience
from ncg.scheduling.models import Session


class Command(BaseCommand):
    help = "Re-expand audience rules into invitations for one or all scheduled sessions."

    def add_arguments(self, parser):
        parser.add_argument("--session-id", type=int, default=None)

    def handle(self, *args, **options):
        qs = Session.objects.filter(state="SCHEDULED")
        if options["session_id"]:
            qs = qs.filter(pk=options["session_id"])
        for session in qs.iterator():
            created = expand_audience(session)
            self.stdout.write(f"session {session.pk}: +{created} invitations")
