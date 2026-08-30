"""
The DRF permission class. One check, one place.

A permission decision touches hierarchy, role and scope at once. That is the
argument this whole codebase rests on: three tables, one query, one transaction,
no network hop in the middle of an authorisation decision.
"""

from rest_framework.permissions import BasePermission

from ncg.access import api as access


class IsAuthenticatedStaff(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


class WithinScope(BasePermission):
    """
    Object-level scope check. The view supplies the org node an object belongs
    to via `scope_node_for(obj)`; everything else is the same rule everywhere.
    """

    def has_object_permission(self, request, view, obj):
        node = view.scope_node_for(obj)
        return access.may_act_on(request.user, node)
