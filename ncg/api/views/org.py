from django.db.models import Count
from rest_framework.response import Response

from ncg.classrooms.models import Classroom
from ncg.common.db import dashboard_db
from ncg.common.enums import OrgUnitKind
from ncg.devices.models import Device
from ncg.org import api as org
from ncg.org.models import OrgUnit

from ..serializers.org import OrgUnitSerializer, SchoolDetailSerializer
from .base import ScopedAPIView, ordering_param, paginate

ORG_ORDERING = {
    "name": ("name",),
    "kind": ("kind", "name"),
    "code": ("code",),
    "children": ("child_count",),
}


class TreeView(ScopedAPIView):
    """
    One level of the tree at a time — or, with `q` and/or `kind`, a search
    across the whole subtree instead of just direct children.

    Never the whole tree: at 1.5M schools a client that asks for everything is a
    client that never finishes. The UI walks down, which is also how people
    think about the hierarchy — `children` is paginated the same way every
    other list endpoint here is, rather than trusting `q` to keep results small.

    `kind` alone (no `q`) still has to search the subtree, not just direct
    children: a state incharge may grant a TEACHER role straight to a school
    two levels down, so "find every SCHOOL under my scope" has to look past
    the immediate district layer, not stop at it.
    """

    def get(self, request):
        node = self.scope_node()
        qp = request.query_params
        parent_id = qp.get("parent")
        if parent_id:
            parent = OrgUnit.objects.get(pk=parent_id)
            self.require(parent)
        else:
            parent = node

        search = qp.get("q")
        kind = qp.get("kind")
        base = org.subtree(parent) if (search or kind) else OrgUnit.objects.filter(parent=parent)
        children = base.annotate(child_count=Count("children"))

        if search:
            children = children.filter(name__icontains=search)
        if kind:
            children = children.filter(kind=kind)
        # Inactive nodes are hidden by default in both branches — the old code
        # only applied this to direct children, so a name search could surface
        # a retired school the plain listing would never show.
        active = qp.get("active", "true")
        if active != "all":
            children = children.filter(active=active.lower() in ("1", "true", "yes"))

        children = children.order_by(*ordering_param(request, ORG_ORDERING, ("kind", "name")))

        return Response(
            {
                "node": OrgUnitSerializer(parent).data,
                "breadcrumb": OrgUnitSerializer(org.ancestors(parent), many=True).data,
                "children": paginate(
                    request, children, OrgUnitSerializer, default_limit=100, max_limit=500
                ),
            }
        )


class NodeDetailView(ScopedAPIView):
    def get(self, request, node_id):
        node = self.require(OrgUnit.objects.get(pk=node_id))
        if node.kind != OrgUnitKind.SCHOOL:
            return Response(OrgUnitSerializer(node).data)

        node.classroom_count = Classroom.objects.filter(school=node).count()
        node.device_count = Device.objects.filter(classroom__school=node).count()
        return Response(SchoolDetailSerializer(node).data)


class SummaryView(ScopedAPIView):
    """
    Counts for whatever the caller is currently looking at. Read from the
    replica: this is a dashboard query and must never sit on the primary write
    path, which is the whole reason the replica exists in Phase 1.
    """

    def get(self, request):
        node = self.scope_node()
        schools = org.schools_in(node)
        return Response(
            {
                "scope": OrgUnitSerializer(node).data,
                "states": org.subtree(node).filter(kind=OrgUnitKind.STATE).count(),
                "districts": org.subtree(node).filter(kind=OrgUnitKind.DISTRICT).count(),
                "schools": schools.count(),
                "classrooms": Classroom.objects.using(dashboard_db())
                .filter(school__in=schools).count(),
                "devices": Device.objects.using(dashboard_db())
                .filter(classroom__school__in=schools).count(),
            }
        )
