"""
URL configuration.

The mounted URL groups depend on ROLE (see core/roles.py). A `web` process
serves everything; a `media` process serves only LiveKit webhooks; an
`edge-capture` process in a state data centre serves only the two device routes
it needs and cannot reach the staff API at all. That is enforced here rather
than by a reverse proxy, so the guarantee survives a misconfigured proxy.
"""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from drf_yasg import openapi
from drf_yasg.views import get_schema_view
from rest_framework import permissions

from core import roles

schema_view = get_schema_view(
    openapi.Info(
        title="National Classroom Grid API",
        default_version="v1",
        description="Control plane for the National Classroom Grid.",
        contact=openapi.Contact(email="info@nanokernel.net"),
    ),
    public=True,
    permission_classes=(permissions.AllowAny,),
)

GROUPS = roles.URL_GROUPS.get(settings.ROLE, roles.URL_GROUPS[roles.WEB])

urlpatterns = []

if "admin" in GROUPS:
    urlpatterns += [path("admin/", admin.site.urls)]

if "staff_api" in GROUPS:
    urlpatterns += [
        path("api/", include("ncg.api.urls")),
        re_path(r"^swagger/$", schema_view.with_ui("swagger", cache_timeout=0), name="swagger-ui"),
        re_path(r"^redoc/$", schema_view.with_ui("redoc", cache_timeout=0), name="redoc"),
        re_path(
            r"^swagger(?P<format>\.json|\.yaml)$",
            schema_view.without_ui(cache_timeout=0),
            name="schema-json",
        ),
    ]

if "device_api" in GROUPS:
    urlpatterns += [path("device/", include("ncg.deviceapi.urls"))]
elif "device_api_capture" in GROUPS:
    urlpatterns += [path("device/", include("ncg.deviceapi.capture_urls"))]

if "media_webhooks" in GROUPS:
    urlpatterns += [path("media/", include("ncg.media.urls"))]

if "ops" in GROUPS:
    urlpatterns += [
        path("ops/", include("ncg.ops.urls")),
    ]

admin.site.site_header = "National Classroom Grid"
admin.site.site_title = "NCG Admin"
admin.site.index_title = "Control plane"
