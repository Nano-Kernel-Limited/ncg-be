# National Classroom Grid — control plane

One Django project. Several process roles. One system of record.

Live classroom platform for ~1,500,000 government schools: one teacher
broadcasts to many classrooms, each classroom is a single shared device with no
student accounts, and attendance is a headcount from a teacher-triggered still.

Design documents live one directory up — `architecture.html`, `diagrams.md`,
`structure.md`.

## Why this shape

The architecture document's §8 recommended a modular monolith and this follows
it. The house pattern in `vpa-be` — YAML config, observability stack, Caddy,
one Makefile — is carried over. `microservice-resilience` (the vendored
health/metrics/circuit-breaker library `vpa-be` also carried) was removed —
this deployment doesn't call other services, so its own resilience tooling
had no client to protect; `ops/role/` is the one ops endpoint left. What is
not carried over from `vpa-be` at all is the split into separate Django
projects, for one reason:

> Every table in §7 foreign-keys into the same tree. Audience expansion joins
> classrooms to org nodes; a permission check joins roles to scope. Across a
> service boundary those become fan-out HTTP joins with no transaction around
> them. `expand_audience` at state scope touches six figures of rows.

Independent scaling comes from process roles instead, which cost a settings flag
rather than a network hop. The boundaries a service split would have bought are
in `.importlinter` and enforced in CI.

## Roles

| Role | Process | Scales with |
|---|---|---|
| `web` | gunicorn / WSGI | staff users |
| `media` | uvicorn / ASGI | LiveKit webhooks, room events |
| `worker-detect` | celery `-Q detect` | capture bursts — the only core-hungry role |
| `worker-outbox` | celery `-Q outbox` | fact volume |
| `beat` | celery beat | fixed — retention sweep, rollups, dictionaries |
| `edge-capture` | gunicorn / WSGI | Phase 2: runs in a state data centre, serves two device routes, makes no authorisation decision |

The role decides which URLs are mounted (`core/urls.py`) and which queues are
consumed. It never changes the schema.

## Layout

```
core/            Django project — settings, urls, celery, routers, roles
ncg/
  common/  audit/  outbox/            platform
  org/  identity/  access/  staff/    hierarchy and identity
  classrooms/  devices/  routing/     estate
  scheduling/  media/  capture/  detection/
  insights/  monitoring/              reporting
  api/  deviceapi/  adminsite/  ops/  edges
config/          dev.yml, preprod.yml, prod.yml, test.yml
tests/           the invariants, as tests
observability/             prometheus, grafana, jaeger, otel
```

Each module exposes a public surface in `api.py`. Other modules call those
functions; they do not traverse each other's models. `org.api.subtree_ids(node)`,
never `classroom.school.parent.parent`.

## Running it

```bash
cp .env.example .env          # fill in POSTGRES_PASSWORD, JWT_SECRET
make dev-install
docker compose up -d db redis
make migrate
make seed                     # national org root + national edge region
make superuser
make run                      # http://localhost:8000/admin/
```

Other roles:

```bash
make run-media        # ASGI, port 8004
make worker-detect
make worker-outbox
make beat
make run-edge         # Phase 2 rehearsal, port 8005 — try reaching /api/
```

## The staff API

`ncg/api/` serves the console in `../ncg-fe`. Auth is a JWT this deployment
issues — there is no external identity provider, so lock-out, the forced first
password change and the audit trail all live here.

```
POST /api/auth/login              GET  /api/org/tree?parent=
GET  /api/auth/me                 GET  /api/org/summary?scope=
POST /api/auth/password           GET  /api/org/nodes/<id>

GET  /api/people/users            GET  /api/scheduling/sessions
POST /api/people/users            POST /api/scheduling/sessions
GET  /api/people/roles/grantable  POST /api/scheduling/sessions/<id>/expand
POST /api/people/assignments/<id>/revoke

GET  /api/capture/sessions/<id>/review    GET  /api/estate/classrooms
GET  /api/capture/frames/<id>/image       GET  /api/estate/devices
POST /api/capture/frames/confirm          GET  /api/insights/attendance
POST /api/capture/frames/<id>/correct
```

Three properties worth knowing:

- **Every list is scope-filtered before anything else happens.** There is no
  endpoint that returns a row the caller could not have reached by walking the
  tree, and `?scope=` is checked rather than trusted.
- **`roles/grantable` is the delegation rule, exposed.** The client asks what it
  may grant at a node instead of computing it, so the rule lives in one place.
- **A frame list carries no image URL.** Fetching a still is a separate request
  that writes to the audit log. Viewing a photograph of a classroom of minors is
  an event, not a side effect of opening a list.

## Demo data

```bash
make seed-demo                    # ~12 schools, seconds
make seed-demo SCALE=medium       # ~160 schools, ~5s
make seed-demo SCALE=large        # ~4,000 schools / 36,000 classrooms, ~70s
make reseed-demo SCALE=medium     # wipe and rebuild
```

Deterministic — the same `SEED=` produces the same tree, so a bug found against
demo data can be reproduced by whoever you hand it to. Every account's password
is `demo1234`; try `superadmin`, `si_kl`, `coord_kl_00`.

It builds real districts, schools with observed downlink figures (some *below*
the 1 Mbps floor, which is the interesting case), classrooms, enrolled devices
across four vendors, staff at every role, and sessions in all three states.
Captures are deliberately imperfect: about 4% of classrooms never upload, low
confidence frames sit in the review queue, and frames past the retention window
are mostly swept with a visible backlog left over.

The top of the role tree is granted through `access.grant`, so the delegation
rule is exercised and the audit chain has real entries. School-level roles are
bulk-inserted — the chain serialises writers by design, and at large scale that
is thousands of serialised transactions. `--audit-all` grants everything
properly and takes about 5x as long, which is the honest cost of the guarantee.

To watch the retention sweep do its work:

```bash
make seed-demo SCALE=medium
make purge-frames        # deletes the objects, keeps every headcount
```

That works locally because `config/dev.yml` selects the `filesystem` storage
backend. `minio` is the production path and is still unwritten.

## Checks

```bash
make check
make lint-imports     # module boundaries
make test             # the invariants
```

## The four invariants

Stated in §8, and each has a home in the code:

| Invariant | Where |
|---|---|
| Postgres is truth; ClickHouse is derived | `ncg/insights/clickhouse.py` |
| No authorisation decision reads ClickHouse | `.importlinter`, contract 3 |
| Nothing writes back to Postgres from an analytics query | `ncg.insights` holds no Postgres session |
| ClickHouse is rebuildable | `make rebuild-facts` |

## Phase 2 — what is already in place

State data centres are not built. Four things exist now so that adding them is
configuration rather than rework:

1. **Devices never hold an endpoint.** `GET /device/session/{id}/endpoints`
   resolves playback, capture and stage URLs at join, through `ncg.routing`.
   In Phase 1 every answer names the national data centre. This is
   non-negotiable with a 1.5M third-party fleet nobody can reconfigure.
2. **`capture_frame.storage_region`** is written on every row from the first
   migration, defaulting to `national`.
3. **Stills are never read synchronously in a request** — `ncg/capture/storage.py`
   issues presigned URLs, so the object store can change buildings without
   touching a view.
4. **The read replica exists from day one**, co-located, with dashboard reads
   already routed at it (`core/routers.py`).

The `edge-capture` role is the migration target and can be run today.

## Compliance posture

Processing imagery of minors for a government department. Detection only, never
recognition — no face embeddings, no biometric templates, no student identity
anywhere in the schema. Frames carry an enforced `purge_after` and are separated
from the count, so purging imagery costs no analytics.

`capture_retention_days` in `config/*.yml` is the primary privacy control now
that there is no geographic containment. The value there is a placeholder.

**A DPIA is required before any capture beyond a consented pilot.** Nothing here
is legal advice.

## Not yet wired

Deliberately left as `NotImplementedError` with the contract stated, because
each needs a spike rather than a guess:

- `ncg/capture/storage.py` — the MinIO backend (a `filesystem` backend exists for dev)
- `ncg/detection/tasks.py::run_model` — the detection model
- `ncg/media/api.py` — LiveKit token issuance
- `ncg/insights/` — ClickHouse client, fact inserts, rollup refresh
- `ncg/deviceapi/views.py` — device signature verification
