# ============================================================================
# National Classroom Grid — control plane
#
# One Django project. Several process ROLES. The role is the unit of scaling
# and of deployment topology; it is never a unit of data ownership.
# ============================================================================

VENV   := .venv
PYTHON := $(VENV)/bin/python
PIP    := $(VENV)/bin/pip
CELERY := $(CURDIR)/$(VENV)/bin/celery
MANAGE := $(PYTHON) manage.py

PORT_web   := 8000
PORT_media := 8004
PORT_edge  := 8005

.DEFAULT_GOAL := help

# ----------------------------------------------------------------------------
# Environment
# ----------------------------------------------------------------------------
.PHONY: venv install dev-install compile compile-dev clean

venv:
	python3 -m venv $(VENV)

install: venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

dev-install: install
	$(PIP) install -r requirements-dev.txt

compile:
	$(VENV)/bin/pip-compile requirements.in -o requirements.txt

compile-dev:
	$(VENV)/bin/pip-compile requirements-dev.in -o requirements-dev.txt

clean:
	find . -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
	find . -name '*.pyc' -delete

# ----------------------------------------------------------------------------
# Quality
# ----------------------------------------------------------------------------
.PHONY: lint format check lint-imports test

lint:
	$(VENV)/bin/flake8 ncg core --max-line-length=110

format:
	$(VENV)/bin/black ncg core

# The module boundaries, enforced. A service split would have bought these with
# network hops; this buys them with a CI job.
lint-imports:
	$(VENV)/bin/lint-imports

check:
	$(MANAGE) check

test:
	$(MANAGE) test

# ----------------------------------------------------------------------------
# Schema
# ----------------------------------------------------------------------------
.PHONY: makemigrations migrate migrate-telemetry superuser setup seed seed-demo reseed-demo backfill-staff-ids

makemigrations:
	$(MANAGE) makemigrations

migrate:
	$(MANAGE) migrate
	$(MANAGE) migrate --database=telemetry

superuser:
	$(MANAGE) createsuperuser

setup: migrate seed
	@echo "control plane ready"

# Phase 1 needs exactly one region row and one national root. Without them
# nothing resolves an endpoint and nothing has a scope.
seed:
	$(MANAGE) seed_baseline

# Demo data. SCALE=small|medium|large, SEED=<int> for a different draw.
# Deterministic: the same SEED gives the same tree, so a bug found here can be
# reproduced by whoever you hand it to.
SCALE ?= small
SEED  ?= 20260818
seed-demo: seed
	$(MANAGE) seed_demo --scale $(SCALE) --seed $(SEED) $(ARGS)

reseed-demo: seed
	$(MANAGE) seed_demo --scale $(SCALE) --seed $(SEED) --reset $(ARGS)

# One-time: assigns staff_id to every account that predates the field.
# Idempotent — safe to re-run.
backfill-staff-ids:
	$(MANAGE) backfill_staff_ids

# ----------------------------------------------------------------------------
# Roles — each is a separately scalable process off one image
# ----------------------------------------------------------------------------
.PHONY: run run-media run-edge worker-detect worker-outbox beat run-all

run:
	ROLE=web $(MANAGE) runserver 0.0.0.0:$(PORT_web)

run-media:
	ROLE=media $(VENV)/bin/uvicorn core.asgi:application --host 0.0.0.0 --port $(PORT_media) --reload

# Phase 2 rehearsal: the state-data-centre profile, run locally. It serves two
# device routes and cannot reach the staff API — try it and see.
run-edge:
	ROLE=edge-capture $(MANAGE) runserver 0.0.0.0:$(PORT_edge)

worker-detect:
	ROLE=worker-detect $(CELERY) -A core worker -Q detect -l info -c 4

worker-outbox:
	ROLE=worker-outbox $(CELERY) -A core worker -Q outbox,default -l info -c 2

beat:
	ROLE=beat $(CELERY) -A core beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler

run-all:
	@$(MAKE) -j4 run run-media worker-detect worker-outbox

# ----------------------------------------------------------------------------
# Operations
# ----------------------------------------------------------------------------
.PHONY: purge-frames verify-audit-chain expand-audience drain-outbox rebuild-facts clickhouse-schema

# Compliance machinery, not housekeeping: with no geographic containment the
# retention window is the primary privacy control.
purge-frames:
	$(MANAGE) purge_expired_frames

verify-audit-chain:
	$(MANAGE) verify_audit_chain

expand-audience:
	$(MANAGE) expand_audience $(ARGS)

drain-outbox:
	$(MANAGE) shell -c "from ncg.insights.tasks import drain_outbox; print(drain_outbox())"

# Idempotent (CREATE ... IF NOT EXISTS) — safe on every deploy, not just the first.
clickhouse-schema:
	$(MANAGE) sync_clickhouse_schema

# Invariant 4 made executable: ClickHouse can be dropped entirely and replayed.
# Replays the FULL outbox history, not just PENDING rows — see rebuild_facts
# for why that distinction matters.
rebuild-facts:
	$(MANAGE) rebuild_facts

# ----------------------------------------------------------------------------
# Docker / observability
# ----------------------------------------------------------------------------
.PHONY: docker-build docker-up docker-down metrics-up tracing-up

docker-build:
	docker compose build

docker-up:
	docker compose up -d

docker-down:
	docker compose down

metrics-up:
	docker compose -f observability/docker-compose.metrics.yml up -d

tracing-up:
	docker compose -f observability/docker-compose.jaeger.yml up -d

# ----------------------------------------------------------------------------
.PHONY: help
help:
	@echo "National Classroom Grid — control plane"
	@echo ""
	@echo "  make dev-install     create .venv and install everything"
	@echo "  make migrate         apply schema to default + telemetry"
	@echo "  make seed-demo       demo data (SCALE=small|medium|large)"
	@echo "  make run             web role       (staff API, admin, device API)"
	@echo "  make run-media       media role     (ASGI, LiveKit webhooks)"
	@echo "  make run-edge        edge role      (Phase 2 rehearsal, 2 routes)"
	@echo "  make worker-detect   detection queue"
	@echo "  make worker-outbox   outbox drain"
	@echo "  make beat            scheduled work incl. the retention sweep"
	@echo ""
	@echo "  make lint-imports    enforce the module boundaries"
	@echo "  make purge-frames    run the retention sweep now"
	@echo "  make verify-audit-chain"
