"""
ClickHouse DDL — the schema this whole app treats as disposable.

Nothing here is a Django migration. There is no migration history to keep in
sync with Postgres, no rollback path to maintain: every statement is
`CREATE ... IF NOT EXISTS`, so running this against an empty ClickHouse and
running it against yesterday's ClickHouse produce the same result. That is
what "rebuildable" (invariant 4) means in practice — `make rebuild-facts`
drops the volume, this recreates the schema, `drain_outbox` replays it full.

Dictionaries read Postgres through the `replica` connection, never `default` —
the same "dashboard reads never touch the write path" rule the ORM-side
`dashboard_db()` helper enforces, applied on the ClickHouse side instead.
"""

from django.conf import settings


def _replica_dsn():
    db = settings.DATABASES["replica"]
    return {
        "host": db["HOST"],
        "port": str(db.get("PORT") or 5432),
        "user": db["USER"],
        "password": db["PASSWORD"],
        "db": db["NAME"],
    }


FACT_ATTENDANCE = """
CREATE TABLE IF NOT EXISTS fact_attendance
(
    session_id   UInt64,
    classroom_id UInt64,
    phase        LowCardinality(String),
    headcount    UInt16,
    method       LowCardinality(String),
    dedup_key    String,
    version      UInt64,
    ingested_at  DateTime64(3) DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(version)
ORDER BY (session_id, classroom_id, phase)
"""

# One row per (session, invited classroom) — a broadcast session reaches many
# classrooms at once, and "how many hours did class run" means different
# things depending on who's asking: a school wants hours ITS classrooms
# received (sum duration over the classroom_ids in scope), a principal wants
# it broken down by teacher. Both read off this same table; neither needs the
# other duplicated. `teacher_id` is denormalised onto every row rather than
# looked up via a session dictionary because it is the one dimension the
# breakdown-by-teacher query groups by directly, on the hot path.
FACT_SESSION_CLASSROOM = """
CREATE TABLE IF NOT EXISTS fact_session_classroom
(
    session_id       UInt64,
    classroom_id     UInt64,
    teacher_id       UInt64,
    subject_id       UInt64,
    grade            UInt8,
    duration_seconds UInt32,
    dedup_key        String,
    version          UInt64,
    ingested_at      DateTime64(3) DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(version)
ORDER BY (session_id, classroom_id)
"""

# One row per calendar date a session was scheduled on — the one dimension no
# fact row carries directly, since `session` in Postgres is truth for it and
# the fact table only knows a session by its integer id.
DICT_SESSION = """
CREATE DICTIONARY IF NOT EXISTS dict_session
(
    id UInt64,
    teacher_id UInt64,
    session_date Date
)
PRIMARY KEY id
SOURCE(POSTGRESQL(
    host '{host}' port {port} user '{user}' password '{password}' db '{db}'
    query 'SELECT id, teacher_id, scheduled_start::date AS session_date FROM session'
))
LAYOUT(HASHED())
LIFETIME(300)
"""

DICT_SCHOOL = """
CREATE DICTIONARY IF NOT EXISTS dict_school
(
    id UInt64,
    name String,
    code String
)
PRIMARY KEY id
SOURCE(POSTGRESQL(
    host '{host}' port {port} user '{user}' password '{password}' db '{db}'
    query "SELECT id, name, code FROM org_unit WHERE kind = 'SCHOOL'"
))
LAYOUT(HASHED())
LIFETIME(300)
"""

DICT_CLASSROOM = """
CREATE DICTIONARY IF NOT EXISTS dict_classroom
(
    id UInt64,
    school_id UInt64,
    name String,
    grade UInt8
)
PRIMARY KEY id
SOURCE(POSTGRESQL(
    host '{host}' port {port} user '{user}' password '{password}' db '{db}'
    table 'classroom'
))
LAYOUT(HASHED())
LIFETIME(300)
"""

DICT_TEACHER = """
CREATE DICTIONARY IF NOT EXISTS dict_teacher
(
    id UInt64,
    first_name String,
    last_name String
)
PRIMARY KEY id
SOURCE(POSTGRESQL(
    host '{host}' port {port} user '{user}' password '{password}' db '{db}'
    table 'app_user'
))
LAYOUT(HASHED())
LIFETIME(300)
"""

DICT_SUBJECT = """
CREATE DICTIONARY IF NOT EXISTS dict_subject
(
    id UInt64,
    code String,
    name String
)
PRIMARY KEY id
SOURCE(POSTGRESQL(
    host '{host}' port {port} user '{user}' password '{password}' db '{db}'
    table 'subject'
))
LAYOUT(HASHED())
LIFETIME(300)
"""

# Rollups are grouped by the SESSION's calendar date via dict_session, not by
# `ingested_at` — a correction landing days later must land in the rollup for
# the day the class actually happened, not the day it was typed in.
#
# Grouping on argMax(headcount, version) rather than summing raw rows is what
# makes this safe to schedule-refresh from a ReplacingMergeTree that has not
# finished background-merging duplicate versions away yet: argMax picks the
# highest version per (session_id, classroom_id, phase) explicitly, so a
# correction that has not been merged out of the underlying parts is still
# counted once, at its latest value, never twice.
ATTENDANCE_DAILY_ROLLUP_TABLE = """
CREATE TABLE IF NOT EXISTS attendance_daily_rollup
(
    school_id         UInt64,
    date              Date,
    headcount_start   UInt64,
    headcount_end     UInt64,
    classrooms_start  UInt64,
    classrooms_end    UInt64
)
ENGINE = MergeTree
ORDER BY (school_id, date)
"""

ATTENDANCE_DAILY_ROLLUP_MV = """
CREATE MATERIALIZED VIEW IF NOT EXISTS attendance_daily_rollup_mv
REFRESH EVERY 5 MINUTE
TO attendance_daily_rollup
AS
SELECT
    dictGet('dict_classroom', 'school_id', classroom_id)         AS school_id,
    dictGet('dict_session', 'session_date', session_id)          AS date,
    sumIf(latest_headcount, phase = 'START')                     AS headcount_start,
    sumIf(latest_headcount, phase = 'END')                       AS headcount_end,
    countIf(phase = 'START')                                     AS classrooms_start,
    countIf(phase = 'END')                                       AS classrooms_end
FROM
(
    SELECT
        session_id,
        classroom_id,
        phase,
        argMax(headcount, version) AS latest_headcount
    FROM fact_attendance
    GROUP BY session_id, classroom_id, phase
)
GROUP BY school_id, date
"""

# Path A (see ncg.insights.tasks' module docstring): telemetry straight to
# ClickHouse, never through the outbox. A chat message or a raised hand isn't
# a business fact anything needs Postgres-transactional consistency for —
# there's nothing to correct after the fact and nothing that has to commit
# atomically with anything else — so plain MergeTree, not ReplacingMergeTree:
# every row is final the moment it lands. `classroom_id = 0` marks a
# teacher-originated event (their own chat message); classrooms never raise
# a hand as anyone but themselves, so `hand_raise` rows always carry one.
TELEMETRY_ENGAGEMENT = """
CREATE TABLE IF NOT EXISTS telemetry_engagement
(
    session_id   UInt64,
    classroom_id UInt64,
    event_type   LowCardinality(String),
    at           DateTime64(3) DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (session_id, at)
"""


def ensure_schema(client):
    """
    Idempotent by construction (every statement is `IF NOT EXISTS`) — safe to
    run on every deploy, not just the first one.
    """
    dsn = _replica_dsn()
    client.command(FACT_ATTENDANCE)
    client.command(FACT_SESSION_CLASSROOM)
    client.command(TELEMETRY_ENGAGEMENT)
    for ddl in (DICT_SESSION, DICT_SCHOOL, DICT_CLASSROOM, DICT_TEACHER, DICT_SUBJECT):
        client.command(ddl.format(**dsn))
    client.command(ATTENDANCE_DAILY_ROLLUP_TABLE)
    client.command(ATTENDANCE_DAILY_ROLLUP_MV)
