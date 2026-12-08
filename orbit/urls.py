from django.urls import path

from . import views

app_name = "orbit"
urlpatterns = [
    path("", views.orbit_view, name="view"),
    path("api/state/", views.api_state, name="api_state"),
]
