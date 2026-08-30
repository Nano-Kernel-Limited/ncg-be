"""
Public surface of ncg.audit. Every other module writes audit through `record`
and reads through `for_target` — nothing imports the model directly.
"""

import hashlib
import json

from django.db import transaction

from .models import AuditLog

FRAME_VIEWED = "frame.viewed"
FRAME_PURGED = "frame.purged"
ROLE_GRANTED = "role.granted"
ROLE_REVOKED = "role.revoked"
USER_CREATED = "user.created"
DEVICE_ENROLLED = "device.enrolled"
CAPTURE_TRIGGERED = "capture.triggered"
HEADCOUNT_CORRECTED = "headcount.corrected"
SESSION_STARTED = "session.started"
SESSION_ENDED = "session.ended"


def _digest(prev, payload):
    material = json.dumps(payload, sort_keys=True, default=str) + (prev or "")
    return hashlib.sha256(material.encode()).hexdigest()


@transaction.atomic
def record(*, action, target_type, target_id, actor=None, scope_node_id=None, **detail):
    """
    Append one entry. Called inside the caller's transaction so that an audited
    action and its audit row commit or roll back together.

    The chain head is read FOR UPDATE, which serialises writers. That is the
    intended cost: an unserialised chain is not a chain.
    """
    prev = (
        AuditLog.objects.select_for_update()
        .order_by("-id")
        .values("digest")
        .first()
    )
    prev_digest = prev["digest"] if prev else ""
    payload = {
        "action": action,
        "target_type": target_type,
        "target_id": str(target_id),
        "actor_id": getattr(actor, "id", None),
        "scope_node_id": scope_node_id,
        "detail": detail,
    }
    return AuditLog.objects.create(
        actor_id=getattr(actor, "id", None),
        actor_label=getattr(actor, "username", "") or "",
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        scope_node_id=scope_node_id,
        detail=detail,
        prev_digest=prev_digest,
        digest=_digest(prev_digest, payload),
    )


def for_target(target_type, target_id):
    return AuditLog.objects.filter(target_type=target_type, target_id=str(target_id))


def verify_chain(start_id=0, limit=None):
    """
    Walk the chain and return the id of the first row whose digest does not
    follow from its predecessor, or None. Exposed as `make verify-audit-chain`.
    """
    qs = AuditLog.objects.filter(id__gt=start_id).order_by("id")
    if limit:
        qs = qs[:limit]
    prev_digest = ""
    first = True
    for row in qs.iterator():
        if not first and row.prev_digest != prev_digest:
            return row.id
        payload = {
            "action": row.action,
            "target_type": row.target_type,
            "target_id": row.target_id,
            "actor_id": row.actor_id,
            "scope_node_id": row.scope_node_id,
            "detail": row.detail,
        }
        if row.digest != _digest(row.prev_digest, payload):
            return row.id
        prev_digest = row.digest
        first = False
    return None
