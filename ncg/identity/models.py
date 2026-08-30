from django.contrib.auth.models import AbstractUser
from django.db import models


class AppUser(AbstractUser):
    """
    A staff account. There are no student accounts and there never will be —
    the endpoint is a room, not a person, and no student identity exists
    anywhere in this schema.

    With no external identity provider, the platform owns the whole credential
    lifecycle: creation, reset, lock-out, revocation. Every one of those events
    is written to ncg.audit.
    """

    phone = models.CharField(max_length=16, blank=True)
    staff_id = models.CharField(
        max_length=64, unique=True, null=True, blank=True,
        help_text="Generated once at creation from role + org hierarchy "
                   "(state/district/school as applicable). Never edited, "
                   "never regenerated — see ncg.identity.staff_id.",
    )
    must_change_password = models.BooleanField(default=True)
    password_changed_at = models.DateTimeField(null=True, blank=True)
    failed_logins = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="created_users"
    )

    class Meta:
        db_table = "app_user"
        indexes = [
            # Next-sequence lookup filters on `staff_id__startswith=prefix` —
            # a plain btree only serves that if the index uses a pattern
            # opclass (same reasoning as OrgUnit.path's prefix-scan index).
            # Coexists with the unique constraint's own index; different job.
            models.Index(
                fields=["staff_id"], name="app_user_staff_id_prefix_idx",
                opclasses=["varchar_pattern_ops"],
            ),
        ]

    def __str__(self):
        return self.username


class DeviceCredential(models.Model):
    """
    A classroom device authenticates with a certificate, not a login. Kept in
    ncg.identity so that both credential kinds have one owner, but deliberately
    not a subclass of AppUser: a device has no scope and can hold no role.
    """

    fingerprint = models.CharField(max_length=64, unique=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    revocation_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "device_credential"

    @property
    def is_active(self):
        return self.revoked_at is None
