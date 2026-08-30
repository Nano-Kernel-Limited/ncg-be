"""
Database router.

Two rules, both load-bearing:

1. Telemetry lives in TimescaleDB. `ncg.monitoring` is the only app allowed
   there and is not allowed anywhere else.
2. Nothing is ever written to `replica`. It exists so that dashboard reads are
   already off the primary write path on the day the replica moves to a state
   data centre.

Read routing to the replica is deliberately NOT automatic. A router cannot tell
a dashboard query from a permission check, and a permission check must never
read a lagging replica. Dashboard code asks for it explicitly:

    Model.objects.using("replica").filter(...)
"""

TELEMETRY_APPS = {"monitoring"}


class NCGRouter:
    def db_for_read(self, model, **hints):
        if model._meta.app_label in TELEMETRY_APPS:
            return "telemetry"
        return None

    def db_for_write(self, model, **hints):
        if model._meta.app_label in TELEMETRY_APPS:
            return "telemetry"
        return None

    def allow_relation(self, obj1, obj2, **hints):
        labels = {obj1._meta.app_label, obj2._meta.app_label}
        if labels & TELEMETRY_APPS and not labels <= TELEMETRY_APPS:
            return False
        return None

    def allow_migrate(self, db, app_label, **hints):
        if db == "replica":
            return False
        if app_label in TELEMETRY_APPS:
            return db == "telemetry"
        return db == "default"
