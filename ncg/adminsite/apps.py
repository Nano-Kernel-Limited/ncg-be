from django.apps import AppConfig


class AdminsiteConfig(AppConfig):
    """
    Django's admin is a real asset here rather than a default: most of what
    coordinators and state staff do is hierarchical CRUD over exactly these
    tables, and getting that generated is worth more than architectural tidiness.

    Registrations live in each module's own admin.py; this app holds only
    cross-cutting admin configuration.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "ncg.adminsite"
    label = "adminsite"
