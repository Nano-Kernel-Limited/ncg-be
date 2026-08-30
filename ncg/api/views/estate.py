from django.db.models import Q
from rest_framework.response import Response

from ncg.classrooms.models import Classroom
from ncg.common.db import dashboard_db
from ncg.devices.models import Device
from ncg.org import api as org

from ..serializers.estate import ClassroomSerializer, DeviceSerializer
from .base import ScopedAPIView, ordering_param, paginate

DEVICE_ORDERING = {
    "school": ("classroom__school__name", "classroom__name"),
    "serial": ("serial",),
    "vendor": ("vendor",),
    "status": ("status",),
    "last_seen": ("last_seen_at",),
    "app_version": ("app_version",),
}


class ClassroomListView(ScopedAPIView):
    def get(self, request):
        node = self.scope_node()
        qs = (
            Classroom.objects.using(dashboard_db())
            .filter(school__in=org.schools_in(node))
            .select_related("school", "device")
            .order_by("school__name", "grade", "section")
        )
        grade = request.query_params.get("grade")
        if grade:
            qs = qs.filter(grade=grade)

        limit = min(int(request.query_params.get("limit", 100)), 500)
        offset = int(request.query_params.get("offset", 0))
        return Response(
            {"count": qs.count(),
             "results": ClassroomSerializer(qs[offset:offset + limit], many=True).data}
        )


class DeviceListView(ScopedAPIView):
    """
    Fleet view. `vendor` is filterable because the supply contract is enforced
    per supplier, and a fleet failure nobody can attribute is a fleet failure
    nobody fixes.
    """

    def get(self, request):
        node = self.scope_node()
        scoped = Device.objects.using(dashboard_db()).filter(
            classroom__school__in=org.schools_in(node)
        )
        # Computed on the scope, before vendor/status/q narrow it — otherwise
        # picking a status would shrink the vendor dropdown along with the
        # results, and a client paging through page 4 would never see the
        # vendors that only appear on page 1.
        vendors = list(scoped.order_by("vendor").values_list("vendor", flat=True).distinct())

        qs = scoped.select_related("classroom", "classroom__school")
        for field in ("vendor", "status"):
            value = request.query_params.get(field)
            if value:
                qs = qs.filter(**{field: value})

        search = request.query_params.get("q")
        if search:
            qs = qs.filter(
                Q(serial__icontains=search)
                | Q(classroom__name__icontains=search)
                | Q(classroom__school__name__icontains=search)
            )

        qs = qs.order_by(*ordering_param(
            request, DEVICE_ORDERING, ("classroom__school__name", "classroom__name")
        ))
        payload = paginate(request, qs, DeviceSerializer, default_limit=100, max_limit=500)
        payload["vendors"] = vendors
        return Response(payload)
