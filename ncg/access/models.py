from django.conf import settings
from django.db import models

from ncg.common.enums import Role
from ncg.common.models import TimeStampedModel
from ncg.org.models import OrgUnit


class RoleAssignment(TimeStampedModel):
    """
    Authority is a pair: a role and a scope node. A user acts on any node at or
    beneath their scope and never outside it.

    A user may hold several assignments — a coordinator responsible for more
    than one district holds one row per district. That is why this is a table
    and not a column on AppUser.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="role_assignments"
    )
    role = models.CharField(max_length=32, choices=Role.choices, db_index=True)
    scope_node = models.ForeignKey(
        OrgUnit, on_delete=models.PROTECT, related_name="role_assignments"
    )

    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="grants_made",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "role_assignment"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "role", "scope_node"],
                condition=models.Q(revoked_at__isnull=True),
                name="one_live_assignment_per_role_and_scope",
            )
        ]
        indexes = [models.Index(fields=["user", "revoked_at"])]

    def __str__(self):
        return f"{self.user} as {self.role} at {self.scope_node}"
