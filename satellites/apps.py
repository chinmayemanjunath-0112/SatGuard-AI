from django.apps import AppConfig


class SatellitesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "satellites"

    def ready(self):
        from . import signals  # noqa: F401
