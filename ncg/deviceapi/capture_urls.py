"""
The edge URL set.

An `edge-capture` process in a state data centre mounts THIS, not urls.py. It
can accept a frame and a heartbeat. It cannot resolve endpoints, cannot reach
the staff API, and cannot answer a question about the hierarchy — enforced in
the URLconf rather than at the proxy, so the guarantee survives a misconfigured
proxy.
"""

from django.urls import path

from .views import CaptureUploadView, HeartbeatView

app_name = "deviceapi_edge"

urlpatterns = [
    path("capture/<int:event_id>/frame", CaptureUploadView.as_view(), name="capture-upload"),
    path("heartbeat", HeartbeatView.as_view(), name="heartbeat"),
]
