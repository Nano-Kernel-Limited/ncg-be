"""
Device authentication.

A classroom device presents a client certificate, not a login. There are no
student accounts, and a device holds no role and no scope — it can prove which
room it is and nothing else. Everything a device is allowed to do is derived
from its classroom, never from a permission it carries.
"""

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from ncg.devices.models import Device
from ncg.identity.models import DeviceCredential


class DeviceCertificateAuthentication(BaseAuthentication):
    def authenticate(self, request):
        # Terminated at the reverse proxy, forwarded as a verified fingerprint.
        fingerprint = request.META.get("HTTP_X_CLIENT_CERT_FINGERPRINT")
        if not fingerprint:
            return None

        try:
            credential = DeviceCredential.objects.get(fingerprint=fingerprint, revoked_at=None)
            device = Device.objects.select_related("classroom").get(credential=credential)
        except (DeviceCredential.DoesNotExist, Device.DoesNotExist):
            raise AuthenticationFailed("unknown or revoked device")

        if device.status != Device.Status.ENROLLED:
            raise AuthenticationFailed("device not enrolled")

        return (None, device)
