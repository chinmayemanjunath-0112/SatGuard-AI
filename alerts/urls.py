from django.urls import path

from . import views

app_name = "alerts"
urlpatterns = [
    path("", views.alert_list, name="list"),
    path("api/summary/", views.api_summary, name="api_summary"),
    path("ack-all/", views.alert_ack_all, name="ack_all"),
    path("<int:pk>/", views.alert_detail, name="detail"),
    path("<int:pk>/acknowledge/", views.alert_ack, name="ack"),
    path("<int:pk>/resolve/", views.alert_resolve, name="resolve"),
]
