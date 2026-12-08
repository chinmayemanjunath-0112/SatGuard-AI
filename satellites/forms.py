from django import forms

from .models import Satellite


class SatelliteForm(forms.ModelForm):
    class Meta:
        model = Satellite
        fields = ["satellite_id", "name", "description", "status", "launch_date",
                  "altitude_km", "eccentricity", "inclination_deg", "raan_deg", "phase_deg",
                  "battery_capacity_wh", "solar_max_w", "payload_power_w",
                  "battery_voltage_warn", "battery_voltage_crit", "temp_warn", "temp_crit",
                  "signal_residual_warn_db", "power_warn_w", "attitude_warn_deg"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2}), "launch_date": forms.DateInput(attrs={"type": "date"})}

    def clean_satellite_id(self):
        sid = self.cleaned_data["satellite_id"].strip().upper()
        if not sid.replace("-", "").replace("_", "").isalnum():
            raise forms.ValidationError("Use letters, digits, '-' or '_' only.")
        return sid

    def clean(self):
        c = super().clean()
        rng = {"altitude_km": (200, 2000), "eccentricity": (0, 0.05), "inclination_deg": (0, 180),
               "raan_deg": (0, 360), "phase_deg": (0, 360), "battery_capacity_wh": (5, 1000),
               "solar_max_w": (5, 1000), "payload_power_w": (0, 500)}
        for f, (lo, hi) in rng.items():
            v = c.get(f)
            if v is not None and not lo <= v <= hi:
                self.add_error(f, f"Must be between {lo} and {hi}.")
        if c.get("battery_voltage_crit") is not None and c.get("battery_voltage_warn") is not None \
                and c["battery_voltage_crit"] >= c["battery_voltage_warn"]:
            self.add_error("battery_voltage_crit", "Critical voltage must be below the warning voltage.")
        if c.get("temp_warn") is not None and c.get("temp_crit") is not None and c["temp_warn"] >= c["temp_crit"]:
            self.add_error("temp_crit", "Critical temperature must be above the warning temperature.")
        return c
