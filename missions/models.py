from django.conf import settings
from django.db import models
from django.utils import timezone


class Mission(models.Model):
    STATUS = [("PLANNED", "Planned"), ("ACTIVE", "Active"), ("COMPLETED", "Completed"), ("ABORTED", "Aborted")]

    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    objective = models.TextField()
    satellite = models.ForeignKey("satellites.Satellite", on_delete=models.PROTECT, related_name="missions")
    status = models.CharField(max_length=10, choices=STATUS, default="PLANNED")
    start_time = models.DateTimeField()
    end_time = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="missions_created")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_time"]

    def __str__(self):
        return f"{self.code} {self.name}"

    @property
    def window_end(self):
        """End of the analysis window (open missions end 'now')."""
        return self.end_time or timezone.now()

    @property
    def duration(self):
        return self.window_end - self.start_time


class MissionAssignment(models.Model):
    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name="assignments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="mission_assignments")
    duty = models.CharField(max_length=60, default="Mission operator")
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("mission", "user")

    def __str__(self):
        return f"{self.user} on {self.mission.code}"
