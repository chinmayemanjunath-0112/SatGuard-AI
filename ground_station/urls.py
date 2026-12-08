from django.urls import path

from . import views

app_name = "ground_station"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("api/status/", views.api_status, name="api_status"),
    path("api/logs/", views.api_logs, name="api_logs"),
    path("stations/add/", views.station_create, name="create"),
    path("stations/<int:pk>/edit/", views.station_update, name="update"),
    path("stations/<int:pk>/delete/", views.station_delete, name="delete"),
]
