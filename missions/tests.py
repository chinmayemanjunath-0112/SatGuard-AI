from datetime import timedelta

from django.utils import timezone

from core import mongo
from core.testing import SatGuardTestCase
from missions import analytics
from missions.models import Mission, MissionAssignment
from telemetry import store
from telemetry.simulator import step


def fmt(dt): return dt.strftime("%Y-%m-%dT%H:%M")


class MissionTests(SatGuardTestCase):
    def setUp(self):
        super().setUp()
        self.t0 = timezone.now() - timedelta(hours=3)
        v, t, docs = self.sat.to_virtual(), 1_800_000_000.0, []
        for i in range(120):
            d = step(v, t, 60.0, []); d["timestamp"] = self.t0 + timedelta(minutes=i); d["satellite_id"] = self.sat.satellite_id; docs.append(d); t += 60
        store.insert_telemetry(docs); self.docs = docs
        self.m = Mission.objects.create(code="M-1", name="Test mission", objective="Check things", satellite=self.sat, status="COMPLETED",
                                        start_time=self.t0, end_time=self.t0 + timedelta(hours=2), created_by=self.admin)

    def data(self, **kw):
        base = {"code": "m-2", "name": "Second", "objective": "Do it", "satellite": self.sat.pk, "status": "PLANNED", "start_time": fmt(timezone.now()), "end_time": ""}
        base.update(kw); return base

    def test_crud_as_admin(self):
        self.login(self.admin)
        r = self.client.post("/missions/add/", self.data()); self.assertEqual(r.status_code, 302, r.context["form"].errors if r.context else "")
        m = Mission.objects.get(code="M-2"); self.client.post(f"/missions/{m.pk}/edit/", self.data(name="Renamed", code="M-2")); m.refresh_from_db(); self.assertEqual(m.name, "Renamed")
        self.client.post(f"/missions/{m.pk}/delete/"); self.assertFalse(Mission.objects.filter(pk=m.pk).exists())

    def test_validation_end_before_start_and_completed_needs_end(self):
        self.login(self.admin)
        self.assertEqual(self.client.post("/missions/add/", self.data(end_time=fmt(timezone.now() - timedelta(days=1)))).status_code, 200)
        self.assertEqual(self.client.post("/missions/add/", self.data(status="COMPLETED")).status_code, 200)

    def test_permissions(self):
        self.login(self.analyst); self.assertEqual(self.client.get("/missions/add/").status_code, 403); self.assertEqual(self.client.get("/missions/").status_code, 200)
        self.login(self.operator); self.assertEqual(self.client.get("/missions/reports/").status_code, 403)       # reports need generate_reports

    def test_assignment_and_duplicate_rejected(self):
        self.login(self.admin)
        self.client.post(f"/missions/{self.m.pk}/assign/", {"user": self.operator.pk, "duty": "Pilot"}); self.client.post(f"/missions/{self.m.pk}/assign/", {"user": self.operator.pk, "duty": "Again"})
        self.assertEqual(MissionAssignment.objects.filter(mission=self.m).count(), 1)

    def test_metrics_match_stored_data_exactly(self):
        m = analytics.period_metrics(self.sat, self.m.start_time, self.m.window_end)
        window = [d for d in self.docs if self.m.start_time <= d["timestamp"] <= self.m.window_end]
        self.assertEqual(m["samples"], len(window))
        self.assertAlmostEqual(m["battery"]["min_pct"], min(d["battery_pct"] for d in window)); self.assertAlmostEqual(m["thermal"]["max_internal"], max(d["temp_internal"] for d in window))

    def test_no_data_window_reports_zero_not_fabricated(self):
        m = analytics.period_metrics(self.sat, self.t0 - timedelta(days=30), self.t0 - timedelta(days=29))
        self.assertEqual(m["samples"], 0); self.assertIsNone(m["battery"]["avg_pct"])

    def test_exports_and_api(self):
        self.login(self.analyst)
        csv = self.client.get(f"/missions/{self.m.pk}/export.csv"); self.assertEqual(csv.status_code, 200); self.assertGreater(len(csv.content.decode().splitlines()), 50)
        pdf = self.client.get(f"/missions/{self.m.pk}/export.pdf"); self.assertEqual(pdf.status_code, 200); self.assertTrue(pdf.content.startswith(b"%PDF"))
        j = self.client.get(f"/missions/{self.m.pk}/api/metrics/").json(); self.assertTrue(j["ok"]); self.assertEqual(j["metrics"]["samples"], 120)
        self.assertEqual(self.client.get("/missions/reports/export.pdf?satellite=TST-SAT-01").status_code, 200)

    def test_summary_is_labelled_demo_without_key(self):
        self.login(self.analyst)
        with self.settings(LLM_API_KEY=""):
            j = self.client.get(f"/missions/{self.m.pk}/api/summary/").json()
        self.assertEqual(j["source"], "demo"); self.assertTrue(j["summary"])

    def test_compare_validation(self):
        self.login(self.analyst)
        self.assertEqual(self.client.get(f"/missions/reports/compare/?a={self.m.pk}&b={self.m.pk}").status_code, 400)
        m2 = Mission.objects.create(code="M-9", name="Other", objective="x", satellite=self.sat, start_time=self.t0, end_time=self.t0 + timedelta(hours=1))
        r = self.client.get(f"/missions/reports/compare/?a={self.m.pk}&b={m2.pk}").json(); self.assertEqual(len(r["missions"]), 2)
