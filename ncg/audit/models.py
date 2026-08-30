from django.db import models


class AuditLog(models.Model):
    """
    The append-only record of how authority was granted and exercised.

    With no external identity provider to federate with, this table is the only
    account of who created whom and who looked at what. It is never updated and
    never deleted; `ncg.audit.api.record` is the only writer.

    A hash chain is kept so that a deletion is detectable rather than merely
    forbidden: each row commits to the digest of the previous row.
    """

    at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    actor_label = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=64)
    target_id = models.CharField(max_length=64, db_index=True)
    scope_node_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    detail = models.JSONField(default=dict, blank=True)

    prev_digest = models.CharField(max_length=64, blank=True)
    digest = models.CharField(max_length=64, unique=True)

    class Meta:
        db_table = "audit_log"
        indexes = [
            models.Index(fields=["target_type", "target_id", "at"]),
            models.Index(fields=["scope_node_id", "at"]),
        ]

    def __str__(self):
        return f"{self.action} {self.target_type}:{self.target_id}"

    def delete(self, *args, **kwargs):
        raise NotImplementedError("audit_log is append-only")
