"""
Public surface of ncg.access — the delegation rule and the scope check.

Invariant 2: no authorisation decision reads ClickHouse. Every function here
touches the tree in Postgres and nothing else.
"""

from django.db import transaction

from ncg.audit import api as audit
from ncg.common.enums import ROLE_RANK, ROLE_SCOPE_KIND, Role
from ncg.common.errors import DelegationDenied, OutOfScope
from ncg.org import api as org

from .models import RoleAssignment


def assignments(user):
    return RoleAssignment.objects.filter(user=user, revoked_at__isnull=True).select_related(
        "scope_node"
    )


def scopes(user):
    return [a.scope_node for a in assignments(user)]


def highest_role(user):
    roles = [a.role for a in assignments(user)]
    if not roles:
        return None
    return min(roles, key=lambda r: ROLE_RANK[Role(r)])


def may_act_on(user, node):
    """True when `node` is at or beneath any scope the user holds."""
    return any(org.is_within(node, scope) for scope in scopes(user))


def require_scope(user, node):
    if not may_act_on(user, node):
        raise OutOfScope(f"{user} has no scope covering {node}")


def may_delegate(actor, role, node):
    """
    The whole rule, stated once: create only roles strictly below your own,
    only within your own scope, only at the kind of node the role belongs to.

    This is what makes a teacher reachable from two directions — a district
    Coordinator and a school-level School Coordinator both satisfy it, and
    neither needs a special case.
    """
    actor_role = highest_role(actor)
    if actor_role is None:
        return False
    if ROLE_RANK[Role(role)] <= ROLE_RANK[Role(actor_role)]:
        return False
    if node.kind != ROLE_SCOPE_KIND[Role(role)]:
        return False
    return may_act_on(actor, node)


@transaction.atomic
def grant(actor, user, role, node):
    if not may_delegate(actor, role, node):
        raise DelegationDenied(f"{actor} may not grant {role} at {node}")
    assignment = RoleAssignment.objects.create(
        user=user, role=role, scope_node=node, granted_by=actor
    )
    audit.record(
        action=audit.ROLE_GRANTED,
        target_type="app_user",
        target_id=user.pk,
        actor=actor,
        scope_node_id=node.pk,
        role=role,
    )
    return assignment
