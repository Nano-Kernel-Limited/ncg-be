from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework import status
from rest_framework.response import Response

from ncg.access import api as access
from ncg.access.models import RoleAssignment
from ncg.audit import api as audit
from ncg.identity.models import AppUser
from ncg.identity.staff_id import build_staff_id, staff_id_prefix
from ncg.org import api as org
from ncg.org.models import OrgUnit

from ..serializers.people import CreateUserSerializer, UserSerializer
from .base import ScopedAPIView, ordering_param, paginate

USER_ORDERING = {
    "username": ("username",),
    "name": ("first_name", "last_name"),
    "staff_id": ("staff_id",),
    "is_active": ("is_active",),
    "locked_until": ("locked_until",),
}


class UserListView(ScopedAPIView):
    def get(self, request):
        node = self.scope_node()
        qp = request.query_params
        role = qp.get("role")
        search = qp.get("q")

        assignments = RoleAssignment.objects.filter(
            scope_node__in=org.subtree(node), revoked_at__isnull=True
        )
        if role:
            assignments = assignments.filter(role=role)

        users = (
            AppUser.objects.filter(id__in=assignments.values("user_id"))
            .prefetch_related("role_assignments__scope_node")
        )
        if search:
            users = users.filter(
                Q(username__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
            )
        is_active = qp.get("is_active")
        if is_active is not None:
            users = users.filter(is_active=is_active.lower() in ("1", "true", "yes"))
        locked = qp.get("locked")
        if locked is not None:
            if locked.lower() in ("1", "true", "yes"):
                users = users.filter(locked_until__isnull=False)
            else:
                users = users.filter(locked_until__isnull=True)

        users = users.order_by(*ordering_param(request, USER_ORDERING, ("username",)))
        return Response(paginate(request, users, UserSerializer, default_limit=50, max_limit=200))

    @transaction.atomic
    def post(self, request):
        """
        Create a user and grant their first role in one transaction.

        The delegation rule is checked by ncg.access.grant, not here — this view
        does not know what the rule is, and that is deliberate. If the grant is
        refused the user is never created, which is why the two are atomic.
        """
        serializer = CreateUserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        node = OrgUnit.objects.select_related("parent__parent").get(pk=data["scope_node"])

        user = self._create_user(data, node, request.user)
        access.grant(request.user, user, data["role"], node)
        audit.record(
            action=audit.USER_CREATED, target_type="app_user", target_id=user.pk,
            actor=request.user, scope_node_id=node.pk, role=data["role"],
        )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    def _create_user(self, data, node, created_by):
        """
        The staff ID is generated here rather than on the model — it needs
        the exact role+node being granted, which only this call site knows.

        Retries on a sequence collision rather than locking: two admins
        creating a teacher at the same school in the same instant is rare
        enough that a short retry loop is simpler than a counter table, and
        the unique constraint on `staff_id` is what actually guarantees no
        two accounts ever collide.
        """
        prefix = staff_id_prefix(data["role"], node)
        sequence = AppUser.objects.filter(staff_id__startswith=prefix).count() + 1
        for attempt in range(5):
            try:
                with transaction.atomic():
                    return AppUser.objects.create_user(
                        username=data["username"],
                        password=data["password"],
                        first_name=data["first_name"],
                        last_name=data["last_name"],
                        phone=data["phone"],
                        created_by=created_by,
                        staff_id=build_staff_id(data["role"], node, sequence + attempt),
                    )
            except IntegrityError as exc:
                if "staff_id" not in str(exc):
                    raise
        raise IntegrityError("could not allocate a unique staff ID after 5 attempts")


class UserDetailView(ScopedAPIView):
    def get(self, request, user_id):
        user = AppUser.objects.prefetch_related("role_assignments__scope_node").get(pk=user_id)
        self.assert_reachable(user)
        return Response(UserSerializer(user).data)

    def assert_reachable(self, user):
        """A user is visible only if one of their scopes is inside yours."""
        for assignment in access.assignments(user):
            if access.may_act_on(self.request.user, assignment.scope_node):
                return
        from rest_framework.exceptions import PermissionDenied

        raise PermissionDenied("user is outside your scope")


class RevokeRoleView(ScopedAPIView):
    @transaction.atomic
    def post(self, request, assignment_id):
        from django.utils import timezone

        assignment = RoleAssignment.objects.select_related("scope_node").get(pk=assignment_id)
        self.require(assignment.scope_node)

        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        audit.record(
            action=audit.ROLE_REVOKED, target_type="app_user", target_id=assignment.user_id,
            actor=request.user, scope_node_id=assignment.scope_node_id, role=assignment.role,
        )
        return Response({"detail": "revoked"})


class GrantableRolesView(ScopedAPIView):
    """
    Which roles the caller may grant at a given node.

    The client asks rather than deciding, so the rule lives in exactly one
    place. A UI that computed this itself would drift the first time the
    hierarchy changed.
    """

    def get(self, request):
        node = self.scope_node()
        from ncg.common.enums import Role

        return Response(
            {
                "scope": {"id": node.pk, "name": node.name, "kind": node.kind},
                "roles": [
                    role for role in Role.values
                    if access.may_delegate(request.user, role, node)
                ],
            }
        )
