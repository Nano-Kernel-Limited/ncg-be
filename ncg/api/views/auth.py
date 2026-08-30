from datetime import timedelta

import jwt
from django.conf import settings
from django.contrib.auth import authenticate
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from ncg.access import api as access
from ncg.audit import api as audit
from ncg.common.enums import ROLE_RANK, ROLE_SCOPE_KIND, Role
from ncg.identity.models import AppUser

from ..permissions import IsAuthenticatedStaff
from ..serializers.people import UserSerializer

LOCKOUT_THRESHOLD = 5
LOCKOUT_MINUTES = 15


class LoginView(APIView):
    """
    The platform owns the whole credential lifecycle — there is no external
    identity provider to hand this to. So lock-out, the forced first password
    change and the audit trail all live here.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "")
        password = request.data.get("password", "")

        try:
            existing = AppUser.objects.get(username=username)
        except AppUser.DoesNotExist:
            existing = None

        if existing and existing.locked_until and existing.locked_until > timezone.now():
            return Response(
                {"detail": "account locked", "locked_until": existing.locked_until},
                status=status.HTTP_423_LOCKED,
            )

        user = authenticate(request, username=username, password=password)
        if user is None:
            if existing:
                existing.failed_logins += 1
                if existing.failed_logins >= LOCKOUT_THRESHOLD:
                    existing.locked_until = timezone.now() + timedelta(minutes=LOCKOUT_MINUTES)
                    existing.failed_logins = 0
                existing.save(update_fields=["failed_logins", "locked_until"])
            return Response({"detail": "invalid credentials"}, status=status.HTTP_401_UNAUTHORIZED)

        user.failed_logins = 0
        user.last_login = timezone.now()
        user.save(update_fields=["failed_logins", "last_login"])

        expires = timezone.now() + timedelta(hours=settings.JWT_EXPIRATION_HOURS)
        token = jwt.encode(
            # RFC 7519 requires `sub` to be a string, and PyJWT enforces it.
            {
                "sub": str(user.pk),
                "exp": int(expires.timestamp()),
                "iat": int(timezone.now().timestamp()),
            },
            settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        )
        return Response(
            {
                "access": token,
                "expires_at": expires,
                "must_change_password": user.must_change_password,
                "user": profile_payload(user),
            }
        )


class MeView(APIView):
    permission_classes = [IsAuthenticatedStaff]

    def get(self, request):
        return Response(profile_payload(request.user))


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticatedStaff]

    def post(self, request):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError

        current = request.data.get("current_password", "")
        new = request.data.get("new_password", "")

        if not request.user.check_password(current):
            return Response({"detail": "current password is wrong"},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(new, request.user)
        except ValidationError as exc:
            return Response({"new_password": list(exc.messages)},
                            status=status.HTTP_400_BAD_REQUEST)

        request.user.set_password(new)
        request.user.must_change_password = False
        request.user.password_changed_at = timezone.now()
        request.user.save()
        audit.record(action="password.changed", target_type="app_user",
                     target_id=request.user.pk, actor=request.user)
        return Response({"detail": "password changed"})


def profile_payload(user):
    """
    Everything the client needs to render only what this user may actually do.

    `grantable_roles` in particular is the server's own delegation rule, sent to
    the UI so the two cannot drift: the client hides what the server would
    refuse, rather than reimplementing why.
    """
    assignments = list(access.assignments(user))
    highest = access.highest_role(user)
    grantable = []
    if highest is not None:
        grantable = [
            {"role": role, "scope_kind": ROLE_SCOPE_KIND[Role(role)]}
            for role in Role.values
            if ROLE_RANK[Role(role)] > ROLE_RANK[Role(highest)]
        ]

    return {
        **UserSerializer(user).data,
        "highest_role": highest,
        "scopes": [
            {
                "id": a.scope_node_id,
                "name": a.scope_node.name,
                "kind": a.scope_node.kind,
                "role": a.role,
                "depth": a.scope_node.depth,
            }
            for a in assignments
        ],
        "grantable_roles": grantable,
        "is_superuser": user.is_superuser,
    }
