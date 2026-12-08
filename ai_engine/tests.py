from datetime import timedelta
from unittest import mock

from django.utils import timezone

from ai_engine import analysis, assistant, llm, ml
from core import mongo
from core.testing import SatGuardTestCase
from telemetry import engine, store
from telemetry.models import SimulationState
from telemetry.simulator import step


def doc_for(sat, scenario="NOMINAL", minutes=1, fault_age_min=0):
    v = sat.to_virtual(); v.scenario = scenario
    t = 1_800_000_000.0
    if scenario != "NOMINAL":
        v.fault_started_unix = t - fault_age_min * 60
    d = None
    for _ in range(minutes):
        d = step(v, t, 60.0, []); t += 60
    d["timestamp"] = timezone.now(); d["satellite_id"] = sat.satellite_id
    return d


class MLTests(SatGuardTestCase):
    def test_model_loads_and_reports_metrics(self):
        info = ml.model_info(); self.assertIsNotNone(info); self.assertGreater(info["metrics"]["recall"], 0.5); self.assertGreater(info["metrics"]["precision"], 0.5)

    def test_normal_sample_scores_below_threshold(self):
        res = ml.score_docs([doc_for(self.sat, minutes=30)])[0]; self.assertFalse(res["is_anomaly"]); self.assertLess(res["anomaly_score"], 0.5)

    def test_severe_faults_flagged_and_attributed(self):
        cases = {"THERMAL_FAULT": "temp", "POWER_FAULT": "solar", "LOAD_SPIKE": "power|current", "ATTITUDE_FAULT": "roll|pitch|yaw|angular"}
        for scenario, expect in cases.items():
            d = doc_for(self.sat, scenario, minutes=30, fault_age_min=40)
            res = ml.score_docs([d])[0]
            self.assertTrue(res["is_anomaly"], f"{scenario} not flagged: {res['anomaly_score']}")
            import re
            self.assertTrue(re.search(expect, res["top_parameters"][0]["parameter"]), f"{scenario} blamed {res['top_parameters'][0]['parameter']}")

    def test_score_increases_with_fault_severity(self):
        early = ml.score_docs([doc_for(self.sat, "THERMAL_FAULT", 30, fault_age_min=10)])[0]["anomaly_score"]
        late = ml.score_docs([doc_for(self.sat, "THERMAL_FAULT", 30, fault_age_min=40)])[0]["anomaly_score"]
        self.assertGreater(late, early)

    def test_analysis_is_stored_and_summary_recommends_steps(self):
        d = doc_for(self.sat, "THERMAL_FAULT", 30, fault_age_min=40)
        res = ml.score_docs([d]); a = analysis.analyze_docs(self.sat, [d], res)[0]; analysis.store_analysis([a])
        self.assertEqual(mongo.col(mongo.ANOMALY).count_documents({"satellite_id": self.sat.satellite_id}), 1)
        s = analysis.health_summary(self.sat, d, a, [])
        self.assertIn("anomal", s["text"].lower()); self.assertTrue(s["steps"])


class AssistantTests(SatGuardTestCase):
    def setUp(self):
        super().setUp()
        s = SimulationState.load(); s.is_running = True; s.save(); engine.tick(now=timezone.now() + timedelta(seconds=30), force=True)

    @mock.patch.object(llm, "is_configured", return_value=False)
    def test_demo_mode_is_labelled_and_uses_real_data(self, _):
        r = assistant.ask(self.admin, "What is the health of TST-SAT-01?", self.sat)
        self.assertEqual(r["source"], "demo"); self.assertIn("TST-SAT-01", r["content"]); self.assertRegex(r["content"], r"\d")

    @mock.patch.object(llm, "is_configured", return_value=True)
    @mock.patch.object(llm, "complete", return_value="LLM says hello")
    def test_llm_path_is_labelled_llm(self, *_):
        r = assistant.ask(self.admin, "Summarize today's telemetry", self.sat); self.assertEqual(r["source"], "llm"); self.assertEqual(r["content"], "LLM says hello")

    @mock.patch.object(llm, "is_configured", return_value=True)
    def test_llm_failure_falls_back_and_says_so(self, _):
        with mock.patch.object(llm, "complete", side_effect=llm.LLMError("boom")):
            r = assistant.ask(self.admin, "status?", self.sat)
        self.assertEqual(r["source"], "demo"); self.assertIn("boom", r["fallback_reason"])

    @mock.patch.object(llm, "is_configured", return_value=False)
    def test_history_persist_and_clear(self, _):
        assistant.ask(self.admin, "hello", self.sat); self.assertEqual(len(assistant.history(self.admin)), 2)
        self.assertEqual(assistant.clear_history(self.admin), 2); self.assertEqual(assistant.history(self.admin), [])

    @mock.patch.object(llm, "is_configured", return_value=False)
    def test_chat_endpoint_validation_and_permissions(self, _):
        self.login(self.analyst)
        self.assertEqual(self.client.post("/ai/api/chat/", {"message": ""}).status_code, 400)
        self.assertEqual(self.client.post("/ai/api/chat/", {"message": "x" * 1001}).status_code, 400)
        self.assertEqual(self.client.post("/ai/api/chat/", {"message": "health?"}).json()["source"], "demo")
        self.client.logout(); self.assertEqual(self.client.post("/ai/api/chat/", {"message": "hi"}).status_code, 401)

    def test_api_key_never_in_rendered_pages(self):
        with self.settings(LLM_API_KEY="sk-secret-123", LLM_PROVIDER="anthropic"):
            self.login(self.admin)
            for u in ("/ai/", "/ai/assistant/", "/", "/ai/api/chat/history/"):
                self.assertNotContains(self.client.get(u), "sk-secret-123")


class ChatCsrfRegression(SatGuardTestCase):
    """The browser posts multipart forms with CSRF enforced; this used to crash with RawPostDataException (HTTP 500)."""

    @mock.patch.object(llm, "is_configured", return_value=False)
    def test_form_post_with_csrf_enforced_and_json_post(self, _):
        from django.test import Client
        c = Client(enforce_csrf_checks=True); c.login(username="t_admin", password="Test-Pass-98765")
        c.get("/ai/"); token = c.cookies["csrftoken"].value
        r = c.post("/ai/api/chat/", {"message": "hello", "satellite": "TST-SAT-01"}, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(r.status_code, 200); self.assertEqual(r.json()["source"], "demo")
        r = c.post("/ai/api/chat/", '{"message": "hi json"}', content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(r.status_code, 200)
        r = c.post("/ai/api/chat/", "{bad", content_type="application/json", HTTP_X_CSRFTOKEN=token); self.assertEqual(r.status_code, 400)
