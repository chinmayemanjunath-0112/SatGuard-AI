from django.urls import path

from . import views

app_name = "satellites"
urlpatterns = [
    path("", views.satellite_list, name="list"),
    path("settings/", views.settings_page, name="settings"),
    path("select/", views.select_satellite, name="select"),
    path("add/", views.satellite_create, name="create"),
    path("<int:pk>/", views.satellite_detail, name="detail"),
    path("<int:pk>/edit/", views.satellite_update, name="update"),
    path("<int:pk>/delete/", views.satellite_delete, name="delete"),
    path("<int:pk>/scenario/", views.set_scenario, name="scenario"),
]
