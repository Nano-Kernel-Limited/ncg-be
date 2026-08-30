from ncg.routing import api as routing

from .models import Device  # noqa: F401


def endpoints_for_device(device):
    """
    What the device is told at session join. Delegates to ncg.routing so that
    there is exactly one place in the codebase that decides where bytes go.
    """
    return routing.endpoints_for(device.classroom)
