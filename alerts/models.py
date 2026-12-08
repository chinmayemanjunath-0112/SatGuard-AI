from django.conf import settings
from django.db import models


class Alert(models.Model):
    SEVERITY = [("CRITICAL", "Critical"), ("WARNING", "Warning"), ("INFO", "Information")]
    STATUS = [("OPEN", "Open"), ("ACKNOWLEDGED", "Acknowledged"), ("RESOLVED", "Resolved")]
    CATEGORY = [("POWER", "Power"), ("THERMAL", "Thermal"), ("COMM", "Communication"),
                ("ATTITUDE", "Attitude"), ("ANOMALY", "ML anomaly"), ("SYSTEM", "System")]

    satellite = models.ForeignKey("satellites.Satellite", on_delete=models.CASCADE, related_name="alerts")
    rule = models.CharField(max_length=40)                     # e.g. BATTERY_VOLTAGE
    dedupe_key = models.CharField(max_length=80, db_index=True)  # "<sat>:<rule>"
    category = models.CharField(max_length=10, choices=CATEGORY)
    severity = models.CharField(max_length=10, choices=SEVERITY)
    status = models.CharField(max_length=14, choices=STATUS, default="OPEN", db_index=True)
    title = models.CharField(max_length=160)
    message = models.TextField(blank=True)
    parameter = models.CharField(max_length=40, blank=True)
    value = models.FloatField(null=True, blank=True)
    threshold = models.FloatField(null=True, blank=True)

    first_seen = models.DateTimeField(db_index=True)      # telemetry timestamp of the first trigger
    last_seen = models.DateTimeField()
    occurrences = models.PositiveIntegerField(default=1)  # how many samples confirmed it (dedupe counter)
    clear_count = models.PositiveSmallIntegerField(default=0)

    acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    resolved_at = models.DateTimeField(null=True, blank=True)
    auto_resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-first_seen", "-id"]
        indexes = [models.Index(fields=["satellite", "status"])]

    def __str__(self):
        return f"[{self.severity}] {self.satellite.satellite_id} {self.title}"
