"""
Shared view machinery.

One rule runs through all of it: a list is filtered by the caller's scope before
anything else happens, and an object is checked against that scope before it is
returned. There is no endpoint that returns a row the caller could not have
reached by walking the tree.
"""

from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView, exception_handler

from ncg.access import api as access
from ncg.common.errors import DelegationDenied, NCGError, OutOfScope
from ncg.org import api as org
from ncg.org.models import OrgUnit

from ..permissions import IsAuthenticatedStaff


def ncg_exception_handler(exc, context):
    """Domain errors are 403 or 400, never 500."""
    if isinstance(exc, (OutOfScope, DelegationDenied)):
        return Response({"detail": str(exc), "code": type(exc).__name__},
                        status=status.HTTP_403_FORBIDDEN)
    if isinstance(exc, NCGError):
        return Response({"detail": str(exc), "code": type(exc).__name__},
                        status=status.HTTP_400_BAD_REQUEST)
    return exception_handler(exc, context)


def ordering_param(request, allowed, default):
    """
    Validate `?ordering=` against an allowlist of {public name: field or
    tuple of fields}. A bare name sorts ascending, a `-`-prefixed name
    descending. Only names in `allowed` ever reach `.order_by()` — a list
    endpoint is public API surface, not a place to hand a client the ORM's
    field-traversal syntax.

    An unrecognised or missing name falls back to `default` rather than
    raising, so a client built against an older allowlist degrades to the
    natural order instead of 400ing.
    """
    raw = request.query_params.get("ordering", "")
    desc = raw.startswith("-")
    fields = allowed.get(raw[1:] if desc else raw)
    if not fields:
        return default
    if isinstance(fields, str):
        fields = (fields,)
    return tuple(f"-{f}" if desc else f for f in fields)


def paginate(request, qs, serializer_cls, default_limit, max_limit):
    """The one slicing pattern every list endpoint here uses: count, then a
    bounded window. Consolidated so `limit`/`offset` parsing and the cap
    can't drift between endpoints."""
    limit = min(int(request.query_params.get("limit", default_limit)), max_limit)
    offset = max(int(request.query_params.get("offset", 0)), 0)
    return {
        "count": qs.count(),
        "results": serializer_cls(qs[offset:offset + limit], many=True).data,
    }


class ScopedAPIView(APIView):
    permission_classes = [IsAuthenticatedStaff]

    def scope_node(self, required=True, param="scope"):
        """
        Resolve the ?scope= node and check the caller may act on it. Defaults to
        the caller's own highest scope, which is what makes every list endpoint
        safe by default rather than safe by remembering to filter.
        """
        raw = self.request.query_params.get(param) or self.request.data.get(param)
        if raw:
            try:
                node = OrgUnit.objects.get(pk=raw)
            except OrgUnit.DoesNotExist:
                raise PermissionDenied("unknown scope")
            access.require_scope(self.request.user, node)
            return node

        scopes = access.scopes(self.request.user)
        if not scopes:
            raise PermissionDenied("no scope assigned")
        if required and len(scopes) > 1:
            # Ambiguous on purpose: a coordinator over three districts must say
            # which one, rather than have the server pick.
            return min(scopes, key=lambda n: n.depth)
        return scopes[0]

    def require(self, node):
        access.require_scope(self.request.user, node)
        return node

    def visible_schools(self, node):
        return org.schools_in(node)
