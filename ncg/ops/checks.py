"""
Deployment checks.

`manage.py check --deploy` runs these. They exist because the failures they
catch are silent: a short JWT secret still signs tokens, and a national
deployment reading a placeholder retention window still stores frames.
"""

from django.conf import settings
from django.core.checks import Error, Warning, register

MIN_JWT_SECRET_BYTES = 32


@register()
def jwt_secret_is_strong(app_configs, **kwargs):
    secret = settings.JWT_SECRET_KEY or ""
    if secret in ("", "fallback-jwt-secret"):
        return [Error("JWT_SECRET_KEY is unset or left at its fallback.", id="ncg.E001")]
    if len(secret.encode()) < MIN_JWT_SECRET_BYTES:
        message = (
            f"JWT_SECRET_KEY is {len(secret.encode())} bytes; HS256 wants at least "
            f"{MIN_JWT_SECRET_BYTES}. Every staff session is signed with this."
        )
        if settings.ENVIRONMENT == "prod":
            return [Error(message, id="ncg.E002")]
        return [Warning(message, id="ncg.W002")]
    return []


@register()
def retention_window_is_deliberate(app_configs, **kwargs):
    """
    With no geographic containment the retention window is the primary privacy
    control. A production deployment silently inheriting the development default
    is the failure this catches.
    """
    if settings.ENVIRONMENT != "prod":
        return []
    if not settings.OBJECT_STORAGE.get("retention_reviewed"):
        return [
            Warning(
                "capture_retention_days has not been marked as reviewed for production. "
                "Set object_storage.retention_reviewed: true in config/prod.yml once the "
                "DPIA has fixed the window.",
                id="ncg.W003",
            )
        ]
    return []


@register()
def edge_role_cannot_write_authority(app_configs, **kwargs):
    """An edge deployment must never be pointed at a writable primary role."""
    from core import roles

    if not roles.is_edge(settings.ROLE):
        return []
    if settings.DATABASES.get("default", {}).get("USER", "").endswith("_readonly"):
        return []
    return [
        Warning(
            "An edge role is connected to the primary with a write-capable user. "
            "It only needs to insert capture rows; consider a restricted role.",
            id="ncg.W004",
        )
    ]
