from django.db import models

from ncg.common.enums import OrgUnitKind
from ncg.common.models import TimeStampedModel


class OrgUnit(TimeStampedModel):
    """
    One node of the administrative tree: national -> state -> district -> school.

    At ~1,500,000 schools a recursive CTE per permission check is not viable, so
    the tree carries a materialised `path` ('/1/12/430/98211/'). A subtree is
    then a prefix scan on an index, which is the operation every authorisation
    decision and every audience expansion performs.

    `path` is maintained by the model, never by hand. Moving a node rewrites the
    subtree, which is rare and deliberately expensive.
    """

    kind = models.CharField(max_length=16, choices=OrgUnitKind.choices, db_index=True)
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=32, unique=True, help_text="UDISE code for schools")
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )

    path = models.CharField(max_length=255, editable=False, db_index=True)
    depth = models.PositiveSmallIntegerField(editable=False, default=0)
    active = models.BooleanField(default=True)

    class Meta:
        db_table = "org_unit"
        indexes = [
            # Prefix scan for subtree queries — the hot path.
            models.Index(fields=["path"], name="org_path_prefix_idx", opclasses=["varchar_pattern_ops"]),
            models.Index(fields=["kind", "parent"]),
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.name}"

    def save(self, *args, **kwargs):
        creating = self._state.adding
        if creating or self._path_stale():
            super().save(*args, **kwargs)
            self.path = f"{self.parent.path if self.parent else '/'}{self.pk}/"
            self.depth = self.parent.depth + 1 if self.parent else 0
            super().save(update_fields=["path", "depth"])
            return
        super().save(*args, **kwargs)

    def _path_stale(self):
        expected = f"{self.parent.path if self.parent else '/'}{self.pk}/"
        return self.path != expected

    @property
    def state_id(self):
        parts = [p for p in self.path.split("/") if p]
        return int(parts[1]) if len(parts) > 1 else None

    @property
    def district_id(self):
        parts = [p for p in self.path.split("/") if p]
        return int(parts[2]) if len(parts) > 2 else None


class SchoolProfile(TimeStampedModel):
    """
    Attributes that only exist for OrgUnits of kind SCHOOL. Kept out of OrgUnit
    so that the tree table — read by every permission check — stays narrow.
    """

    org_unit = models.OneToOneField(
        OrgUnit, on_delete=models.CASCADE, related_name="school_profile"
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    management_type = models.CharField(max_length=64, blank=True)
    medium_of_instruction = models.CharField(max_length=64, blank=True)
    downlink_kbps_observed = models.PositiveIntegerField(
        null=True, blank=True, help_text="Latest measured floor; 1000 is the design minimum"
    )

    class Meta:
        db_table = "school_profile"
