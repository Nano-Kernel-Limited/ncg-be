from django.db import models

from ncg.common.enums import StorageRegion
from ncg.common.models import TimeStampedModel
from ncg.org.models import OrgUnit


class EdgeRegion(TimeStampedModel):
    """
    Where a device should send and fetch bytes.

    In Phase 1 exactly one row exists — `national` — and every device resolves
    to it. In Phase 2 a state data centre is a new row plus a mapping, and the
    fleet follows without a firmware push. This table is the entire migration
    surface, which is why it exists before there is anything to migrate.
    """

    code = models.SlugField(max_length=32, unique=True)
    name = models.CharField(max_length=128)
    kind = models.CharField(
        max_length=16, choices=StorageRegion.choices, default=StorageRegion.NATIONAL
    )

    playback_base_url = models.URLField()
    capture_base_url = models.URLField()
    stage_base_url = models.URLField()

    active = models.BooleanField(default=True)

    class Meta:
        db_table = "edge_region"

    def __str__(self):
        return self.name


class RegionAssignment(TimeStampedModel):
    """
    Maps an org subtree to a region. Assignments are looked up most-specific
    first, so one district can be cut over to a new state site ahead of the
    rest — which is how a Phase 2 rollout is survivable.
    """

    org_unit = models.OneToOneField(
        OrgUnit, on_delete=models.CASCADE, related_name="region_assignment"
    )
    region = models.ForeignKey(EdgeRegion, on_delete=models.PROTECT, related_name="assignments")

    class Meta:
        db_table = "region_assignment"
