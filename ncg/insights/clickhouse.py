"""
ClickHouse access.

Invariants, enforced here rather than remembered:

  * Postgres is truth; ClickHouse is derived. Any disagreement resolves in
    Postgres's favour, always.
  * No authorisation decision reads ClickHouse. Nothing in this module is ever
    imported by ncg.access.
  * Nothing writes back to Postgres from an analytics query. This module has no
    Postgres session at all.
  * ClickHouse is rebuildable. It can be dropped entirely and replayed, which
    makes a ClickHouse failure a reporting outage and never a data-loss event.
"""

import threading

import clickhouse_connect
from django.conf import settings

_local = threading.local()


def client():
    """
    One client per THREAD, not one per process — a `clickhouse_connect.Client`
    holds mutable session state (the in-flight query, its own HTTP session)
    that two requests sharing a single instance can stomp on. Django's dev
    server (and any real WSGI/ASGI deployment) handles requests concurrently
    on a thread pool, and two dashboard queries landing on the same
    millisecond — exactly what happens every time this page loads, since
    `AttendanceSummaryView` and `BreakdownView` both fire on mount — reliably
    reproduced this as a 500 (`ProgrammingError`) during testing when the
    client was a plain module-level singleton. Reused across requests
    handled by the SAME thread, still avoiding a reconnect on every call.
    """
    if not hasattr(_local, "client"):
        cfg = settings.CLICKHOUSE
        _local.client = clickhouse_connect.get_client(
            host=cfg.get("host", "127.0.0.1"),
            port=cfg.get("port", 8123),
            database=cfg.get("database", "default"),
            username=cfg.get("username", "default"),
            password=cfg.get("password", ""),
        )
    return _local.client


def query(sql, params=None):
    """Returns rows as a list of tuples, columns available via `.column_names`."""
    return client().query(sql, parameters=params)


def insert_engagement_event(session_id, classroom_id, event_type):
    """
    Path A (see ncg.insights.tasks' module docstring) — straight in, no
    outbox, no transaction. A dropped engagement event is an acceptable loss
    in a way a dropped attendance fact never is: nothing downstream of this
    reconciles a headcount against it. `classroom_id=0` marks a
    teacher-originated event; see TELEMETRY_ENGAGEMENT in ncg.insights.schema.
    """
    client().insert(
        "telemetry_engagement",
        [[session_id, classroom_id or 0, event_type]],
        column_names=["session_id", "classroom_id", "event_type"],
    )


# Facts carry only integer keys; labels resolve through dictGet at query time,
# so renaming a school updates every historical report at once and no dimension
# data is ever copied twice.
DICTIONARIES = ("dict_school", "dict_classroom", "dict_teacher", "dict_subject", "dict_session")
