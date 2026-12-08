from django.urls import path

from . import views

app_name = "digital_twin"
urlpatterns = [
    path("", views.twin_view, name="view"),
    path("api/state/", views.api_state, name="api_state"),
]
