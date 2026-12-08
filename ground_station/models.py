from django.db import models


class GroundStation(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=80)
    latitude = models.FloatField()
    longitude = models.FloatField()
    altitude_m = models.FloatField(default=0.0)
    min_elevation_deg = models.FloatField(default=5.0)
    antenna_diameter_m = models.FloatField(default=3.0)
    active = models.BooleanField(default=True)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.name}"
