from django.urls import path

from .views import role_view

app_name = "ops"

urlpatterns = [
    path("role/", role_view, name="role"),
]
