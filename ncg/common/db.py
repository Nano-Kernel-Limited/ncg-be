"""
Where a query runs.

One helper, one rule: anything that renders a dashboard reads from the
dashboard alias, and anything that decides something reads from the primary.

The point is not performance today — in Phase 1 the replica is co-located and
the difference is nil. The point is that on the day the replica moves to a state
data centre, the set of queries that follow it is already written down, rather
than discovered by finding out which reports went stale.
"""

from django.conf import settings


def dashboard_db():
    """The alias for reporting reads. Never used for an authorisation decision."""
    return settings.REPLICA_DB_ALIAS
