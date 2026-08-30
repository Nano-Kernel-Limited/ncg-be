import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")

app = Celery("ncg")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

# Queues exist so that a detection backlog can never delay an outbox drain, and
# neither can delay a request. Routing lives here rather than at call sites.
app.conf.task_routes = {
    "ncg.detection.tasks.*": {"queue": "detect"},
    "ncg.outbox.tasks.*": {"queue": "outbox"},
    "ncg.insights.tasks.*": {"queue": "outbox"},
    "ncg.capture.tasks.purge_expired_frames": {"queue": "default"},
}
