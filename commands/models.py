from django.conf import settings
from django.db import models


class Command(models.Model):
    """A command sent to a *simulated* satellite. Never touches real hardware."""

    TYPES = [
        ("REQUEST_TELEMETRY", "Request telemetry"),
        ("ENTER_SAFE_MODE", "Enter safe mode"),
        ("EXIT_SAFE_MODE", "Exit safe mode"),
        ("ACTIVATE_PAYLOAD", "Activate payload"),
        ("DEACTIVATE_PAYLOAD", "Deactivate payload"),
        ("ENABLE_POWER_SAVING", "Enable power-saving mode"),
        ("DISABLE_POWER_SAVING", "Disable power-saving mode"),
        ("RESTART_POWER", "Restart power subsystem"),
        ("RESTART_COMM", "Restart communication subsystem"),
        ("RESTART_PAYLOAD", "Restart payload subsystem"),
        ("REBOOT", "Simulate satellite reboot"),
    ]
    STATUS = [("SUCCESS", "Success"), ("FAILED", "Failed"), ("REJECTED", "Rejected")]

    satellite = models.ForeignKey("satellites.Satellite", on_delete=models.CASCADE, related_name="commands")
    command_type = models.CharField(max_length=24, choices=TYPES)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="commands")
    status = models.CharField(max_length=10, choices=STATUS)
    result_message = models.CharField(max_length=300, blank=True)
    issued_at = models.DateTimeField(auto_now_add=True, db_index=True)
    executed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-issued_at", "-id"]

    def __str__(self):
        return f"{self.satellite.satellite_id} {self.command_type} {self.status}"
