from datetime import timedelta

from django.utils import timezone

from alerts import engine
from alerts.models import Alert
from core.testing import SatGuardTestCase
from telemetry.simulator import step


def sample(sat, ts, **over):
    doc = step(sat.to_virtual(), 1_800_000_000.0, 60.0, [])
    doc.update(over); doc["timestamp"] = ts
    return doc


class AlertEngineTests(SatGuardTestCase):
    def setUp(self):
        super().setUp(); self.t0 = timezone.now()

    def feed(self, n, start=0, **over):
        for i in range(n):
            engine.process_sample(self.sat, sample(self.sat, self.t0 + timedelta(seconds=10 * (start + i)), **over))

    def test_nominal_sample_raises_no_alert(self):
        self.feed(5, battery_voltage=8.0, battery_pct=80, temp_internal=22)
        self.assertEqual(Alert.objects.count(), 0)

    def test_low_voltage_creates_alert_with_severity(self):
        self.feed(1, battery_voltage=6.6, battery_pct=50, temp_internal=22)
        a = Alert.objects.get(rule="BATTERY_VOLTAGE"); self.assertEqual(a.severity, "CRITICAL"); self.assertEqual(a.status, "OPEN")

    def test_persistent_problem_is_deduplicated(self):
        self.feed(30, battery_voltage=6.9, battery_pct=50, temp_internal=22)
        self.assertEqual(Alert.objects.filter(rule="BATTERY_VOLTAGE").count(), 1)
        self.assertEqual(Alert.objects.get(rule="BATTERY_VOLTAGE").occurrences, 30)

    def test_severity_escalates_without_new_alert(self):
        self.feed(2, battery_voltage=6.9, battery_pct=50, temp_internal=22)
        self.feed(2, start=2, battery_voltage=6.5, battery_pct=50, temp_internal=22)
        self.assertEqual(Alert.objects.filter(rule="BATTERY_VOLTAGE").count(), 1)
        self.assertEqual(Alert.objects.get(rule="BATTERY_VOLTAGE").severity, "CRITICAL")

    def test_auto_resolve_after_clear_samples(self):
        self.feed(2, battery_voltage=6.9, battery_pct=50, temp_internal=22)
        self.feed(5, start=2, battery_voltage=8.0, battery_pct=50, temp_internal=22)
        self.assertEqual(Alert.objects.get(rule="BATTERY_VOLTAGE").status, "RESOLVED")

    def test_cooldown_reopens_same_alert_when_flapping(self):
        self.feed(2, battery_voltage=6.9, battery_pct=50, temp_internal=22)
        self.feed(5, start=2, battery_voltage=8.0, battery_pct=50, temp_internal=22)
        self.feed(2, start=7, battery_voltage=6.9, battery_pct=50, temp_internal=22)
        self.assertEqual(Alert.objects.filter(rule="BATTERY_VOLTAGE").count(), 1)
        self.assertEqual(Alert.objects.get(rule="BATTERY_VOLTAGE").status, "OPEN")

    def test_temperature_alert(self):
        self.feed(1, battery_voltage=8.0, battery_pct=80, temp_internal=60)
        self.assertEqual(Alert.objects.get(rule="TEMP_INTERNAL").severity, "CRITICAL")


class AlertViewTests(SatGuardTestCase):
    def setUp(self):
        super().setUp()
        now = timezone.now()
        self.alert = Alert.objects.create(satellite=self.sat, rule="TEMP_INTERNAL", dedupe_key="TST-SAT-01:TEMP_INTERNAL", category="THERMAL", severity="WARNING",
                                          title="Internal temperature high", first_seen=now, last_seen=now)

    def test_operator_acknowledges_and_resolves(self):
        self.login(self.operator)
        self.client.post(f"/alerts/{self.alert.pk}/acknowledge/"); self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "ACKNOWLEDGED"); self.assertEqual(self.alert.acknowledged_by, self.operator)
        self.client.post(f"/alerts/{self.alert.pk}/resolve/"); self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "RESOLVED")

    def test_analyst_can_view_but_not_acknowledge(self):
        self.login(self.analyst)
        self.assertEqual(self.client.get("/alerts/").status_code, 200)
        self.assertEqual(self.client.post(f"/alerts/{self.alert.pk}/acknowledge/").status_code, 403)
        self.alert.refresh_from_db(); self.assertEqual(self.alert.status, "OPEN")

    def test_filter_and_badge_summary(self):
        self.login(self.admin)
        self.assertContains(self.client.get("/alerts/?severity=WARNING"), "Internal temperature high")
        self.assertNotContains(self.client.get("/alerts/?severity=CRITICAL"), "Internal temperature high")
        self.assertEqual(self.client.get("/alerts/api/summary/").json()["open"], 1)
