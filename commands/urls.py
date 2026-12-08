from django.urls import path

from . import views

app_name = "commands"
urlpatterns = [
    path("", views.command_center, name="center"),
    path("api/execute/", views.api_execute, name="api_execute"),
    path("api/history/", views.api_history, name="api_history"),
    path("api/state/<int:pk>/", views.api_state, name="api_state"),
]
