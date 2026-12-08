from django.conf import settings
from django.db import models
from django.utils import timezone


class SimulationState(models.Model):
    """Singleton row controlling the whole simulation (start/stop/speed/clock).

    ``sim_clock`` is the *physics* time used for orbits / sun position. It runs
    ``speed`` times faster than wall-clock time while the simulation is running.
    Stored telemetry timestamps are wall-clock UTC so that reports, alerts and
    commands share one timeline; ``sim_time`` is stored alongside.
    """

    is_running = models.BooleanField(default=True)
    speed = models.FloatField(default=20.0)
    sim_clock = models.DateTimeField(default=timezone.now)
    last_real_tick = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def load(cls):
        obj = cls.objects.first()
        if obj is None:
            obj = cls.objects.create(speed=settings.SIM_DEFAULT_SPEED, is_running=True)
        return obj
