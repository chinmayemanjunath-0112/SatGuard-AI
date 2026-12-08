import math
from unittest import mock

from django.test import override_settings

from core import mongo, orbital
from core.permissions import capabilities_for
from core.testing import SatGuardTestCase


class OrbitalMathTests(SatGuardTestCase):
    def test_period_of_550km_orbit(self):
        self.assertAlmostEqual(orbital.orbit_period_s(550) / 60, 95.5, delta=0.6)       # textbook LEO value

    def test_circular_velocity(self):
        self.assertAlmostEqual(orbital.velocity_kms(550, 0.0, 0.0), 7.59, delta=0.03)

    def test_altitude_and_inclination_bounds_of_ground_track(self):
        t0, lats, alts = 1_800_000_000.0, [], []
        for i in range(0, 6000, 30):
            p = orbital.position_eci(550, 0.0, 97.6, 10.0, 0.0, t0 + i); lat, lon, alt = orbital.subpoint(p, t0 + i)
            lats.append(lat); alts.append(alt); self.assertTrue(-180 <= lon <= 180)
        self.assertAlmostEqual(max(lats), 82.4, delta=1.0)           # |lat| max = 180 - inclination for a retrograde orbit
        self.assertAlmostEqual(sum(alts) / len(alts), 550, delta=15)

    def test_look_angles_overhead_and_horizon(self):
        p = orbital.position_eci(550, 0.0, 97.6, 0.0, 0.0, 1_800_000_000.0)
        lat, lon, _ = orbital.subpoint(p, 1_800_000_000.0)
        az, el, rng = orbital.look_angles(orbital.eci_to_ecef(p, 1_800_000_000.0), lat, lon)
        self.assertGreater(el, 85); self.assertAlmostEqual(rng, 550, delta=15)
        _, el2, _ = orbital.look_angles(orbital.eci_to_ecef(p, 1_800_000_000.0), -lat, lon + 180)
        self.assertLess(el2, 0)

    def test_free_space_path_loss_increases_with_range(self):
        self.assertGreater(orbital.fspl_db(2000), orbital.fspl_db(600) + 9)

    def test_eclipse_happens_on_night_side(self):
        sun = orbital.sun_vector(1_800_000_000.0); p = [-7000 * c for c in sun]
        self.assertTrue(orbital.in_eclipse(p, sun)); self.assertFalse(orbital.in_eclipse([7000 * c for c in sun], sun))


class PermissionTests(SatGuardTestCase):
    def test_capability_matrix(self):
        a, o, n = capabilities_for(self.admin), capabilities_for(self.operator), capabilities_for(self.analyst)
        self.assertTrue(a["manage_users"] and not o["manage_users"] and not n["manage_users"])
        self.assertTrue(o["execute_commands"] and not n["execute_commands"])
        self.assertTrue(n["generate_reports"] and not o["generate_reports"])

    def test_denied_access_is_logged(self):
        from accounts.models import UserActivityLog
        self.login(self.analyst); self.client.get("/users/")
        self.assertTrue(UserActivityLog.objects.filter(user=self.analyst, action__icontains="DENIED").exists())

    def test_403_page_for_html_and_json_for_api(self):
        self.login(self.analyst)
        self.assertEqual(self.client.get("/users/").status_code, 403)
        r = self.client.post("/commands/api/execute/", {"satellite": self.sat.pk, "command": "REBOOT"})
        self.assertEqual(r.status_code, 403); self.assertEqual(r["Content-Type"], "application/json")


class MongoUnavailableTests(SatGuardTestCase):
    def setUp(self):
        super().setUp()
        self.ctx = [override_settings(MONGO_USE_MOCK=False, MONGODB_URI="mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=200", MONGODB_TIMEOUT_MS=200)]
        for c in self.ctx: c.enable()
        mongo.reset_connection()

    def tearDown(self):
        for c in self.ctx: c.disable()
        mongo.reset_connection()

    def test_connection_failure_raises_clear_error(self):
        with self.assertRaises(mongo.MongoUnavailable): mongo.get_db()
        self.assertFalse(mongo.mongo_status()["ok"])

    def test_page_shows_friendly_503(self):
        self.login(self.admin)
        r = self.client.get("/")
        self.assertEqual(r.status_code, 503); self.assertContains(r, "MongoDB", status_code=503)

    def test_api_returns_json_503(self):
        self.login(self.admin)
        r = self.client.get("/telemetry/api/latest/?satellite=TST-SAT-01")
        self.assertEqual(r.status_code, 503); self.assertEqual(r.json()["error"], "mongodb_unavailable")
