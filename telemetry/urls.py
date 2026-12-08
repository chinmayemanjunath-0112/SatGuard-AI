from django.urls import path

from . import views

app_name = "telemetry"
urlpatterns = [
    path("", views.monitoring, name="monitoring"),
    path("api/tick/", views.api_tick, name="api_tick"),
    path("api/latest/", views.api_latest, name="api_latest"),
    path("api/history/", views.api_history, name="api_history"),
    path("api/stats/", views.api_stats, name="api_stats"),
    path("api/sim/", views.api_sim_control, name="api_sim"),
    path("export.csv", views.export_csv, name="export_csv"),
]
