"""
Staff authentication.

Structurally the same as vpa-be's SSOAuthentication, minus the service-token
half: there is no second service to trust here, so a token is either a staff
JWT this deployment issued or it is nothing.
"""

import jwt
from django.conf import settings
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import AppUser


class StaffJWTAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header.startswith("Bearer "):
            return None

        try:
            payload = jwt.decode(
                header[7:],
                settings.JWT_SECRET_KEY,
                algorithms=[settings.JWT_ALGORITHM],
            )
        except jwt.ExpiredSignatureError:
            raise AuthenticationFailed("token expired")
        except jwt.InvalidTokenError:
            raise AuthenticationFailed("invalid token")

        try:
            user = AppUser.objects.get(pk=int(payload["sub"]), is_active=True)
        except (AppUser.DoesNotExist, KeyError, ValueError):
            raise AuthenticationFailed("no such user")

        if user.locked_until and user.locked_until > timezone.now():
            raise AuthenticationFailed("account locked")

        return (user, payload)
