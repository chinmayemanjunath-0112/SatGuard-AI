from datetime import timedelta

from django.utils import timezone

from alerts.models import Alert
from core.testing import SatGuardTestCase
from satellites.models import Satellite
from telemetry import engine
from telemetry.models import SimulationState


class DashboardTests(SatGuardTestCase):
    def test_counts_come_from_database(self):
        Satellite.objects.create(satellite_id="TST-SAT-02", name="Two", status="STANDBY"); Satellite.objects.create(satellite_id="TST-SAT-03", name="Three", status="OFFLINE")
        self.login(self.admin); o = self.client.get("/dashboard/api/overview/").json()
        k = o["stats"]
        self.assertEqual((k["total"], k["active"], k["standby"], k["offline"]), (3, 1, 1, 1))

    def test_alert_count_updates(self):
        now = timezone.now(); Alert.objects.create(satellite=self.sat, rule="X", dedupe_key="a:X", category="POWER", severity="CRITICAL", title="t", first_seen=now, last_seen=now)
        self.login(self.admin); self.assertEqual(self.client.get("/alerts/api/summary/").json()["critical"], 1)

    def test_live_telemetry_reaches_overview(self):
        s = SimulationState.load(); s.is_running = True; s.save(); engine.tick(now=timezone.now() + timedelta(seconds=30), force=True)
        self.login(self.analyst); body = self.client.get("/dashboard/api/overview/").json()
        self.assertIsNotNone(body["cards"][0]["battery_pct"])

    def test_search(self):
        self.login(self.analyst); self.assertContains(self.client.get("/search/?q=Test"), "TST-SAT-01"); self.assertContains(self.client.get("/search/?q=zzzzqq"), "Nothing matches")

    def test_orbit_and_twin_apis(self):
        self.login(self.analyst)
        o = self.client.get("/orbit/api/state/").json(); self.assertTrue(o["simulated"]); self.assertEqual(o["satellites"][0]["satellite_id"], "TST-SAT-01")
        t = self.client.get("/digital-twin/api/state/?satellite=TST-SAT-01").json()["state"]; self.assertEqual(set(t["subsystems"]), {"POWER", "THERMAL", "COMM", "ADCS", "PAYLOAD", "OBC"})
