"""
One-time backfill: assign a staff_id to every existing AppUser that predates
the field, using the same rule new accounts get at creation time — the
user's highest live role and that role's own scope node — applied
retroactively rather than at signup.

Idempotent: only ever looks at users with `staff_id__isnull=True`, so
re-running after a partial failure (or after new accounts have been created
normally in between) just picks up whoever's still missing one.
"""

from django.core.management.base import BaseCommand
from django.db import IntegrityError, transaction

from ncg.access.models import RoleAssignment
from ncg.common.enums import ROLE_RANK, Role
from ncg.identity.models import AppUser
from ncg.identity.staff_id import build_staff_id, staff_id_prefix


class Command(BaseCommand):
    help = "Backfill staff_id for every AppUser that doesn't have one yet."

    def handle(self, *args, **options):
        pending = AppUser.objects.filter(staff_id__isnull=True).order_by("id")
        assigned, skipped = 0, 0

        for user in pending:
            assignment = self._primary_assignment(user)
            if assignment is None:
                # No live role assignment — there is no scope to encode. Left
                # for an operator to look at rather than guessed at.
                skipped += 1
                continue
            if self._assign(user, assignment):
                assigned += 1
            else:
                skipped += 1

        self.stdout.write(f"Assigned {assigned} staff IDs. Skipped {skipped} user(s) with no live role.")

    def _primary_assignment(self, user):
        live = list(
            RoleAssignment.objects.filter(user=user, revoked_at__isnull=True)
            .select_related("scope_node__parent__parent")
        )
        if not live:
            return None
        return min(live, key=lambda a: ROLE_RANK[Role(a.role)])

    def _assign(self, user, assignment):
        node = assignment.scope_node
        prefix = staff_id_prefix(assignment.role, node)
        sequence = AppUser.objects.filter(staff_id__startswith=prefix).count() + 1
        for attempt in range(5):
            try:
                with transaction.atomic():
                    user.staff_id = build_staff_id(assignment.role, node, sequence + attempt)
                    user.save(update_fields=["staff_id"])
                return True
            except IntegrityError as exc:
                if "staff_id" not in str(exc):
                    raise
        self.stderr.write(f"Could not allocate a staff ID for {user.username} (id={user.pk})")
        return False
