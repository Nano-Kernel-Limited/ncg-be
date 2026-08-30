from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class VersionedModel(TimeStampedModel):
    """
    Rows that reach ClickHouse carry a monotonic version so that a late
    correction replaces the figure it corrects instead of being added to it
    (ReplacingMergeTree(version) on the fact table).
    """

    version = models.BigIntegerField(default=0, editable=False)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.version = self.version + 1
        super().save(*args, **kwargs)
