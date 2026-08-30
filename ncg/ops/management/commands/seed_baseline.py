"""
The two rows Phase 1 cannot start without.

Without a national root nothing has a scope, and without a national region
nothing resolves an endpoint. Seeding them explicitly — rather than defaulting
to them in code — is what makes the Phase 2 cutover a data change.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from ncg.common.enums import OrgUnitKind, StorageRegion
from ncg.org.models import OrgUnit
from ncg.routing.models import EdgeRegion


class Command(BaseCommand):
    help = "Create the national org root and the national edge region. Idempotent."

    def handle(self, *args, **options):
        with transaction.atomic():
            root, created = OrgUnit.objects.get_or_create(
                code="IN",
                defaults={"kind": OrgUnitKind.NATIONAL, "name": "India"},
            )
            self.stdout.write(f"org root: {root} ({'created' if created else 'exists'})")

            region, created = EdgeRegion.objects.get_or_create(
                code="national",
                defaults={
                    "name": "National data centre",
                    "kind": StorageRegion.NATIONAL,
                    "playback_base_url": "https://cdn.ncg.localhost",
                    "capture_base_url": "https://capture.ncg.localhost",
                    "stage_base_url": "wss://stage.ncg.localhost",
                },
            )
            self.stdout.write(f"region: {region} ({'created' if created else 'exists'})")
