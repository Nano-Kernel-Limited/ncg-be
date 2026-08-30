"""
Process roles.

One image, one codebase, one schema — several process roles. The role is the
unit of independent scaling and of deployment topology; it is never a unit of
data ownership. Everything writes to the same system of record.

    web           gunicorn/WSGI  — staff API and admin
    media         uvicorn/ASGI   — LiveKit webhooks and room events
    worker-detect celery -Q detect  — head detection, the only core-hungry role
    worker-outbox celery -Q outbox  — drains the outbox into ClickHouse
    beat          celery beat    — retention sweep, dictionary refresh, rollups
    edge-capture  gunicorn/WSGI  — Phase 2: capture + upload routes only, run in
                                   a state data centre next to MinIO and the
                                   detection cores. Rows still go north.
"""

WEB = "web"
MEDIA = "media"
WORKER_DETECT = "worker-detect"
WORKER_OUTBOX = "worker-outbox"
BEAT = "beat"
EDGE_CAPTURE = "edge-capture"

ALL = [WEB, MEDIA, WORKER_DETECT, WORKER_OUTBOX, BEAT, EDGE_CAPTURE]

# Roles that serve HTTP, and the URL groups each mounts.
URL_GROUPS = {
    WEB: ["admin", "staff_api", "device_api", "ops"],
    MEDIA: ["media_webhooks", "ops"],
    EDGE_CAPTURE: ["device_api_capture", "ops"],
}

# An edge role runs outside the national data centre. It may serve devices and
# hold bytes; it may never make an authorisation decision about the hierarchy.
EDGE_ROLES = {EDGE_CAPTURE}


def is_edge(role):
    return role in EDGE_ROLES
