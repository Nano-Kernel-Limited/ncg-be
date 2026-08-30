from django.conf import settings
from django.http import JsonResponse

from core import roles


def role_view(request):
    """What this process is, and whether it is allowed to decide anything."""
    return JsonResponse(
        {
            "service": settings.SERVICE_NAME,
            "role": settings.ROLE,
            "environment": settings.ENVIRONMENT,
            "edge": roles.is_edge(settings.ROLE),
            "url_groups": roles.URL_GROUPS.get(settings.ROLE, []),
        }
    )
