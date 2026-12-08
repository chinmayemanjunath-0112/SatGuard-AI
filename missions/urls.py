from django.urls import path

from . import views

app_name = "missions"
urlpatterns = [
    path("", views.mission_list, name="list"),
    path("add/", views.mission_create, name="create"),
    path("reports/", views.reports, name="reports"),
    path("reports/api/", views.api_report, name="api_report"),
    path("reports/compare/", views.api_compare, name="api_compare"),
    path("reports/export.csv", views.report_csv, name="report_csv"),
    path("reports/export.pdf", views.report_pdf, name="report_pdf"),
    path("<int:pk>/", views.mission_detail, name="detail"),
    path("<int:pk>/edit/", views.mission_update, name="update"),
    path("<int:pk>/delete/", views.mission_delete, name="delete"),
    path("<int:pk>/assign/", views.assignment_add, name="assign"),
    path("<int:pk>/assign/<int:apk>/remove/", views.assignment_remove, name="unassign"),
    path("<int:pk>/api/metrics/", views.api_mission_metrics, name="api_metrics"),
    path("<int:pk>/api/summary/", views.api_mission_summary, name="api_summary"),
    path("<int:pk>/export.csv", views.mission_csv, name="csv"),
    path("<int:pk>/export.pdf", views.mission_pdf, name="pdf"),
]
