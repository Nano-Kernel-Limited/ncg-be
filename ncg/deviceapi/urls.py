from django.urls import path

from .views import (
    CaptureUploadView,
    CurrentSessionView,
    HeartbeatView,
    SessionEndpointsView,
    StageTokenView,
)

app_name = "deviceapi"

urlpatterns = [
    path("session/current", CurrentSessionView.as_view(), name="current-session"),
    path("session/<int:session_id>/endpoints", SessionEndpointsView.as_view(), name="endpoints"),
    path("session/<int:session_id>/stage-token", StageTokenView.as_view(), name="stage-token"),
    path("capture/<int:event_id>/frame", CaptureUploadView.as_view(), name="capture-upload"),
    path("heartbeat", HeartbeatView.as_view(), name="heartbeat"),
]
