"""
Django settings for the National Classroom Grid control plane.

One Django project, several process ROLES (see core/roles.py). The role decides
which URLs are mounted, which Celery queues are consumed, and whether the
process may write to the system of record — it never changes the schema.

Configuration is YAML, loaded from config/<environment>.yml, following the
vpa-be convention. Environment variables are referenced as ${VAR} inside the
YAML and expanded at load time; only secrets live in the environment.
"""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

ENVIRONMENT = os.getenv("environment", "prod")
ROLE = os.getenv("ROLE", "web")

CONFIG_FILE = BASE_DIR / "config" / f"{ENVIRONMENT}.yml"

config = {}
if CONFIG_FILE.exists():
    with open(CONFIG_FILE) as fh:
        config = yaml.safe_load(fh) or {}


def expand_env_vars(node):
    for key, value in node.items():
        if isinstance(value, dict):
            expand_env_vars(value)
        elif isinstance(value, str) and value.startswith("${") and value.endswith("}"):
            node[key] = os.environ.get(value[2:-1], value)


expand_env_vars(config)

app_config = config.get("ncg", {})
global_config = config.get("global", {})
infra_config = global_config.get("infrastructure", {})

SERVICE_NAME = "ncg"

# --------------------------------------------------------------------------
# Infrastructure
# --------------------------------------------------------------------------
DATABASE_HOST = infra_config.get("db_host", "db")
REDIS_HOST = infra_config.get("redis_host", "redis")
REDIS_PORT = infra_config.get("redis_port", 6379)
REDIS_DB = app_config.get("redis_db", 0)

SECRET_KEY = os.getenv("SECRET_KEY", "django-insecure-ncg-change-in-production")
DEBUG = ENVIRONMENT == "dev"

ALLOWED_HOSTS = global_config.get("allowed_hosts", ["*"])
CSRF_TRUSTED_ORIGINS = global_config.get("csrf_trusted_origins", [])
CORS_ALLOWED_ORIGINS = global_config.get("cors_allowed_origins", [])

# --------------------------------------------------------------------------
# Applications
#
# Ordering is the layering from .importlinter, lowest first. It is documentation
# as much as configuration — anything importing downward is a contract breach
# and CI will say so.
# --------------------------------------------------------------------------
NCG_APPS = [
    # tier 0 — platform
    "ncg.common",
    "ncg.audit",
    "ncg.outbox",
    # tier 1 — hierarchy and identity
    "ncg.org",
    "ncg.identity",
    "ncg.access",
    "ncg.staff",
    # tier 2 — estate
    "ncg.classrooms",
    "ncg.devices",
    "ncg.routing",
    # tier 3 — teaching
    "ncg.scheduling",
    "ncg.media",
    "ncg.capture",
    "ncg.detection",
    # tier 4 — reporting
    "ncg.insights",
    "ncg.monitoring",
    # tier 5 — edges
    "ncg.api",
    "ncg.deviceapi",
    "ncg.adminsite",
    "ncg.ops",
]

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "auditlog",
    "simple_history",
    "constance",
    "django_filters",
    "rest_framework",
    "rest_framework.authtoken",
    "drf_yasg",
    "corsheaders",
    "django_celery_beat",
    "oauth2_provider",
]

INSTALLED_APPS = NCG_APPS + DJANGO_APPS + THIRD_PARTY_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "auditlog.middleware.AuditlogMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "core.urls"
WSGI_APPLICATION = "core.wsgi.application"
ASGI_APPLICATION = "core.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

AUTH_USER_MODEL = "identity.AppUser"

# --------------------------------------------------------------------------
# Databases
#
# `default`  — the system of record. Invariant 1: Postgres is truth.
# `replica`  — read-only. Every dashboard query is routed here from day one so
#              that moving it to a state data centre in Phase 2 is a config
#              change and not a hunt for queries that were quietly on the primary.
# `telemetry`— TimescaleDB. Heartbeats at 1.5M devices are ~100M rows a day and
#              cannot share a write path with scheduling.
# --------------------------------------------------------------------------
DATABASES = {
    "default": dict(app_config.get("database", {})),
    "replica": dict(app_config.get("replica_database", {}) or app_config.get("database", {})),
    "telemetry": dict(app_config.get("telemetry_database", {}) or app_config.get("database", {})),
}
for alias in DATABASES:
    if DATABASES[alias]:
        DATABASES[alias]["HOST"] = DATABASES[alias].get("HOST") or DATABASE_HOST

# The replica is a mirror of the primary, not a separate store.
DATABASES["replica"]["TEST"] = {"MIRROR": "default"}

# Which alias dashboard reads go to.
#
# Configurable rather than hardcoded in views, because "there is a replica" is a
# deployment fact, not a code fact: a single-node development box and the test
# suite have no second connection to read from, and a replica connection cannot
# see an uncommitted transaction. Production points this at `replica`; that is
# the whole of the difference.
REPLICA_DB_ALIAS = app_config.get("replica_alias", "replica")

DATABASE_ROUTERS = ["core.routers.NCGRouter"]

# ClickHouse is reached through a driver, never the ORM. It is derived and
# rebuildable (invariant 4), so it is not a Django database and never migrated.
CLICKHOUSE = app_config.get("clickhouse", {})

# --------------------------------------------------------------------------
# Cache, Celery
# --------------------------------------------------------------------------
CACHE_DISABLED = app_config.get("cache_disabled", False)
if CACHE_DISABLED:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}",
        }
    }

CELERY_BROKER_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
CELERY_RESULT_BACKEND = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
CELERY_TIMEZONE = "UTC"
CELERY_TASK_DEFAULT_QUEUE = "default"

# --------------------------------------------------------------------------
# DRF
# --------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "ncg.identity.authentication.StaffJWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.LimitOffsetPagination",
    "PAGE_SIZE": 20,
    # Domain errors (OutOfScope, DelegationDenied) become 403/400, never 500.
    "EXCEPTION_HANDLER": "ncg.api.views.base.ncg_exception_handler",
}

SWAGGER_SETTINGS = {
    "SECURITY_DEFINITIONS": {
        "Bearer": {"type": "apiKey", "name": "Authorization", "in": "header"}
    },
}

OAUTH2_PROVIDER = {
    "SCOPES": {"read": "Read scope", "write": "Write scope"},
    "DEFAULT_SCOPES": ["read"],
    "ACCESS_TOKEN_EXPIRE_SECONDS": 2592000,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 5184000,
    "APPLICATION_MODEL": "oauth2_provider.Application",
}

jwt_config = app_config.get("jwt", {})
JWT_SECRET_KEY = jwt_config.get("secret", "fallback-jwt-secret")
JWT_ALGORITHM = jwt_config.get("algorithm", "HS256")
JWT_EXPIRATION_HOURS = jwt_config.get("expiration_hours", 12)

# --------------------------------------------------------------------------
# Media plane, storage, capture
# --------------------------------------------------------------------------
MEDIA_PLANE = app_config.get("media_plane", {})
OBJECT_STORAGE = app_config.get("object_storage", {})

# The retention window is the primary privacy control now that there is no
# geographic containment. It is enforced at write time (purge_after is stamped
# on every frame) and swept by ncg.capture.tasks.purge_expired_frames.
CAPTURE_RETENTION_DAYS = app_config.get("capture_retention_days", 30)
CAPTURE_NONCE_TTL_SECONDS = app_config.get("capture_nonce_ttl_seconds", 120)

# Phase 1 answers `national` to every device. Phase 2 answers a state region.
DEFAULT_STORAGE_REGION = app_config.get("default_storage_region", "national")

# --------------------------------------------------------------------------
# Misc
# --------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

SESSION_COOKIE_NAME = "sessionid_ncg"
SESSION_COOKIE_AGE = 43200
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
LOGIN_URL = "/admin/login/"
LOGIN_REDIRECT_URL = "/"

CONSTANCE_BACKEND = "constance.backends.memory.MemoryBackend"
try:
    from .plugins.constance import CONSTANCE_CONFIG  # noqa: F401
except ImportError:
    CONSTANCE_CONFIG = {}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
