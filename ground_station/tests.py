from django.utils import timezone

from core.testing import SatGuardTestCase
from ground_station import services
from ground_station.models import GroundStation


class GroundStationTests(SatGuardTestCase):
    def setUp(self):
        super().setUp(); self.gs = GroundStation.objects.create(code="TST-GS", name="Test GS", latitude=13.0, longitude=77.6, is_primary=True)

    def test_predicted_passes_are_consistent(self):
        t = services.sim_now_unix(); passes = services.predict_passes(self.sat, self.gs, t)
        self.assertTrue(passes)
        for p in passes:
            self.assertLess(p["aos"], p["los"]); self.assertGreaterEqual(p["max_el"], self.gs.min_elevation_deg); self.assertLess(p["duration_s"], 1500)   # LEO pass < 25 min

    def test_geometry_visibility_matches_elevation(self):
        g = services.current_geometry(self.sat, self.gs, services.sim_now_unix())
        self.assertEqual(g["visible"], g["elevation"] >= self.gs.min_elevation_deg)

    def test_status_api_and_simulated_label(self):
        self.login(self.analyst); j = self.client.get("/ground-station/api/status/?satellite=TST-SAT-01").json()
        self.assertTrue(j["ok"] and j["simulated"]); self.assertIn("azimuth", j)
        self.assertContains(self.client.get("/ground-station/"), "SIMULATED")

    def test_station_crud_admin_only_and_validation(self):
        data = {"code": "NEW-GS", "name": "New", "latitude": 10, "longitude": 20, "altitude_m": 0, "min_elevation_deg": 5, "antenna_diameter_m": 3, "active": "on"}
        self.login(self.operator); self.assertEqual(self.client.post("/ground-station/stations/add/", data).status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.client.post("/ground-station/stations/add/", {**data, "latitude": 120}).status_code, 200)
        self.assertEqual(self.client.post("/ground-station/stations/add/", data).status_code, 302); gs = GroundStation.objects.get(code="NEW-GS")
        self.client.post(f"/ground-station/stations/{gs.pk}/delete/"); self.assertFalse(GroundStation.objects.filter(code="NEW-GS").exists())
