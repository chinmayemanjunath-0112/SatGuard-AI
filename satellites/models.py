"""Satellite configuration + persistent *simulated* state.

The Satellite row is the single source of truth for the simulated spacecraft
state (operating mode, payload, battery, temperatures...). The telemetry
simulator reads/updates it, commands modify it, the digital twin displays it.
"""
from django.db import models

from telemetry.simulator import VirtualSat  # pure-python simulator state container


class Satellite(models.Model):
    STATUS_CHOICES = [("ACTIVE", "Active"), ("STANDBY", "Standby"), ("OFFLINE", "Offline")]
    MODE_CHOICES = [("NOMINAL", "Nominal"), ("SAFE", "Safe mode")]
    SCENARIO_CHOICES = [
        ("NOMINAL", "Nominal operations"),
        ("POWER_FAULT", "Solar array degradation"),
        ("LOAD_SPIKE", "Abnormal current draw"),
        ("THERMAL_FAULT", "Thermal control failure"),
        ("COMM_FAULT", "Communication degradation"),
        ("ATTITUDE_FAULT", "Attitude control drift"),
    ]

    # --- identity / configuration ---
    satellite_id = models.CharField("Satellite ID", max_length=30, unique=True)
    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="ACTIVE")
    launch_date = models.DateField(null=True, blank=True)

    # --- simulated orbit (see core/orbital.py) ---
    altitude_km = models.FloatField(default=550.0)
    eccentricity = models.FloatField(default=0.001)
    inclination_deg = models.FloatField(default=97.6)
    raan_deg = models.FloatField("RAAN (deg)", default=0.0)
    phase_deg = models.FloatField("Initial phase (deg)", default=0.0)

    # --- hardware configuration ---
    battery_capacity_wh = models.FloatField(default=80.0)
    solar_max_w = models.FloatField("Solar array peak (W)", default=60.0)
    payload_power_w = models.FloatField(default=12.0)

    # --- alert thresholds (configurable per satellite) ---
    battery_voltage_warn = models.FloatField("Battery voltage warning (V)", default=7.0)
    battery_voltage_crit = models.FloatField("Battery voltage critical (V)", default=6.7)
    temp_warn = models.FloatField("Internal temp warning (C)", default=45.0)
    temp_crit = models.FloatField("Internal temp critical (C)", default=55.0)
    signal_residual_warn_db = models.FloatField("Signal drop warning (dB)", default=8.0)
    power_warn_w = models.FloatField("Power draw warning (W)", default=45.0)
    attitude_warn_deg = models.FloatField("Attitude error warning (deg)", default=5.0)

    # --- simulated operating state (mutated by simulator and commands) ---
    operating_mode = models.CharField(max_length=10, choices=MODE_CHOICES, default="NOMINAL")
    power_saving = models.BooleanField(default=False)
    payload_active = models.BooleanField(default=True)
    scenario = models.CharField(max_length=20, choices=SCENARIO_CHOICES, default="NOMINAL")
    fault_started_unix = models.FloatField(null=True, blank=True)
    battery_soc = models.FloatField(default=92.0)
    temp_internal = models.FloatField(default=20.0)
    temp_external = models.FloatField(default=10.0)
    temp_battery = models.FloatField(default=18.0)
    health_score = models.FloatField(default=100.0)
    last_telemetry_at = models.DateTimeField(null=True, blank=True)
    last_reboot_at = models.DateTimeField(null=True, blank=True)
    reboot_count = models.PositiveIntegerField(default=0)
    contact_station = models.CharField(max_length=20, blank=True)  # station in contact now ('' = none)
    anomaly_streak = models.PositiveIntegerField(default=0)  # consecutive ML-flagged samples

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["satellite_id"]

    def __str__(self):
        return f"{self.satellite_id} - {self.name}"

    # --- simulator bridge ---------------------------------------------------
    def to_virtual(self, restarting=()):
        return VirtualSat(
            satellite_id=self.satellite_id, altitude_km=self.altitude_km, eccentricity=self.eccentricity,
            inclination_deg=self.inclination_deg, raan_deg=self.raan_deg, phase_deg=self.phase_deg,
            battery_capacity_wh=self.battery_capacity_wh, solar_max_w=self.solar_max_w,
            payload_power_w=self.payload_power_w, operating_mode=self.operating_mode,
            power_saving=self.power_saving, payload_active=self.payload_active, scenario=self.scenario,
            fault_started_unix=self.fault_started_unix, battery_soc=self.battery_soc,
            temp_internal=self.temp_internal, temp_external=self.temp_external,
            temp_battery=self.temp_battery, restarting=frozenset(restarting),
        )

    STATE_FIELDS = ["battery_soc", "temp_internal", "temp_external", "temp_battery"]

    def apply_virtual(self, v):
        for f in self.STATE_FIELDS:
            setattr(self, f, getattr(v, f))

    # --- display helpers ------------------------------------------------------
    def status_level(self, open_severities=()):
        """Map status + open alerts + health to a colour level.

        NORMAL(green) WARNING(yellow) CRITICAL_WARNING(orange) CRITICAL(red) OFFLINE(grey) STANDBY(cyan)
        """
        if self.status == "OFFLINE":
            return "OFFLINE"
        sev = list(open_severities)
        crit = sev.count("CRITICAL")
        if crit and (self.health_score < 50 or crit >= 2):
            return "CRITICAL"
        if crit:
            return "CRITICAL_WARNING"
        if "WARNING" in sev:
            return "WARNING"
        return "STANDBY" if self.status == "STANDBY" else "NORMAL"

    @property
    def level(self):
        from alerts.models import Alert

        sevs = Alert.objects.filter(satellite=self).exclude(status="RESOLVED").values_list("severity", flat=True)
        return self.status_level(sevs)


class SubsystemConfig(models.Model):
    SUBSYSTEMS = [("POWER", "Electrical power (EPS)"), ("THERMAL", "Thermal control"),
                  ("COMM", "Communication"), ("ADCS", "Attitude control"),
                  ("PAYLOAD", "Payload"), ("OBC", "Onboard computer")]
    STATUS = [("ONLINE", "Online"), ("DEGRADED", "Degraded"), ("OFFLINE", "Offline"), ("RESTARTING", "Restarting")]

    satellite = models.ForeignKey(Satellite, on_delete=models.CASCADE, related_name="subsystems")
    subsystem = models.CharField(max_length=10, choices=SUBSYSTEMS)
    enabled = models.BooleanField(default=True)
    status = models.CharField(max_length=12, choices=STATUS, default="ONLINE")
    restart_until = models.DateTimeField(null=True, blank=True)
    nominal_power_w = models.FloatField(default=0.0)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        unique_together = ("satellite", "subsystem")
        ordering = ["id"]

    def __str__(self):
        return f"{self.satellite.satellite_id}:{self.subsystem}"


DEFAULT_SUBSYSTEM_POWER = {"POWER": 1.0, "THERMAL": 2.5, "COMM": 8.0, "ADCS": 4.0, "PAYLOAD": 12.0, "OBC": 3.0}
