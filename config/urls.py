from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("", include("dashboard.urls")),
    path("satellites/", include("satellites.urls")),
    path("telemetry/", include("telemetry.urls")),
    path("orbit/", include("orbit.urls")),
    path("ai/", include("ai_engine.urls")),
    path("commands/", include("commands.urls")),
    path("alerts/", include("alerts.urls")),
    path("missions/", include("missions.urls")),
    path("ground-station/", include("ground_station.urls")),
    path("digital-twin/", include("digital_twin.urls")),
]

handler403 = "core.views.permission_denied"
