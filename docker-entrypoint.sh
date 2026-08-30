#!/bin/sh
set -e

# Only the web role owns the schema. A worker or an edge process starting
# concurrently must never race a migration.
if [ "$ROLE" = "web" ]; then
    python manage.py migrate --noinput
    python manage.py migrate --database=telemetry --noinput
    python manage.py collectstatic --noinput
fi

case "$ROLE" in
  web)           exec gunicorn --bind 0.0.0.0:8000 --workers 4 core.wsgi:application ;;
  edge-capture)  exec gunicorn --bind 0.0.0.0:8000 --workers 4 core.wsgi:application ;;
  media)         exec uvicorn core.asgi:application --host 0.0.0.0 --port 8000 --workers 2 ;;
  worker-detect) exec celery -A core worker -Q detect -l info -c "${DETECT_CONCURRENCY:-8}" ;;
  worker-outbox) exec celery -A core worker -Q outbox,default -l info -c 2 ;;
  beat)          exec celery -A core beat -l info \
                   --scheduler django_celery_beat.schedulers:DatabaseScheduler ;;
  *)             echo "unknown ROLE: $ROLE" >&2; exit 1 ;;
esac
