from datetime import timedelta

from django.utils import timezone

from core.testing import SatGuardTestCase
from satellites.models import Satellite

FORM = {"satellite_id": "new-sat-9", "name": "New Sat", "description": "", "status": "ACTIVE", "altitude_km": 600, "eccentricity": 0.001, "inclination_deg": 98, "raan_deg": 10, "phase_deg": 20,
        "battery_capacity_wh": 80, "solar_max_w": 60, "payload_power_w": 12, "battery_voltage_warn": 7.0, "battery_voltage_crit": 6.7, "temp_warn": 45, "temp_crit": 55,
        "signal_residual_warn_db": 8, "power_warn_w": 45, "attitude_warn_deg": 5}


class SatelliteCrudTests(SatGuardTestCase):
    def test_admin_create_update_delete(self):
        self.login(self.admin)
        r = self.client.post("/satellites/add/", FORM); self.assertEqual(r.status_code, 302, r.context["form"].errors if r.context else "")
        s = Satellite.objects.get(satellite_id="NEW-SAT-9"); self.assertEqual(s.subsystems.count(), 6)          # signal created default subsystems
        self.client.post(f"/satellites/{s.pk}/edit/", {**FORM, "satellite_id": "NEW-SAT-9", "name": "Renamed"}); s.refresh_from_db(); self.assertEqual(s.name, "Renamed")
        self.client.post(f"/satellites/{s.pk}/delete/"); self.assertFalse(Satellite.objects.filter(pk=s.pk).exists())

    def test_validation_rejects_bad_values(self):
        self.login(self.admin)
        r = self.client.post("/satellites/add/", {**FORM, "altitude_km": 50}); self.assertEqual(r.status_code, 200); self.assertFalse(Satellite.objects.filter(satellite_id="NEW-SAT-9").exists())
        r = self.client.post("/satellites/add/", {**FORM, "satellite_id": "tst-sat-01"}); self.assertEqual(r.status_code, 200)          # duplicate ID

    def test_non_admin_cannot_modify(self):
        for u in (self.operator, self.analyst):
            self.login(u)
            self.assertEqual(self.client.get("/satellites/add/").status_code, 403)
            self.assertEqual(self.client.post(f"/satellites/{self.sat.pk}/delete/").status_code, 403)
        self.assertTrue(Satellite.objects.filter(pk=self.sat.pk).exists())

    def test_selecting_satellite_is_stored_in_session(self):
        other = Satellite.objects.create(satellite_id="TST-SAT-02", name="Two")
        self.login(self.analyst); self.client.post("/satellites/select/", {"satellite": other.pk, "next": "/"})
        self.assertEqual(self.client.session["satellite_id"], other.pk)

    def test_status_level_offline_standby(self):
        self.sat.status = "OFFLINE"; self.sat.save(); self.assertEqual(self.sat.level, "OFFLINE")
