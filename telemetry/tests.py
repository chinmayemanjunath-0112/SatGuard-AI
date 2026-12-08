from datetime import timedelta

from django.utils import timezone

from core import mongo
from core.testing import SatGuardTestCase
from telemetry import engine, store
from telemetry.models import SimulationState
from telemetry.simulator import step


class SimulatorTests(SatGuardTestCase):
    def _run(self, sat, minutes, scenario="NOMINAL"):
        v = sat.to_virtual(); v.scenario = scenario
        t, out = 1_800_000_000.0, []
        for _ in range(minutes):
            out.append(step(v, t, 60.0, [])); t += 60
        return out

    def test_telemetry_is_continuous_not_random_jumps(self):
        rows = self._run(self.sat, 120)
        jumps = [abs(b["battery_pct"] - a["battery_pct"]) for a, b in zip(rows, rows[1:])]
        self.assertLess(max(jumps), 2.0)                        # 1 min step never moves SoC by >2 %
        tj = [abs(b["temp_internal"] - a["temp_internal"]) for a, b in zip(rows, rows[1:])]
        self.assertLess(max(tj), 2.0)

    def test_all_required_parameters_present(self):
        row = self._run(self.sat, 2)[-1]
        for k in ("battery_voltage", "battery_pct", "current_a", "power_consumption_w", "solar_voltage", "solar_current", "solar_power_w", "temp_internal", "temp_external",
                  "temp_battery", "signal_strength_dbm", "snr_db", "comm_status", "data_rate_kbps", "altitude_km", "velocity_kms", "latitude", "longitude", "roll", "pitch", "yaw", "angular_velocity"):
            self.assertIn(k, row)

    def test_eclipse_correlates_with_solar_power(self):
        rows = self._run(self.sat, 200)
        eclipse = [r["solar_power_w"] for r in rows if r["in_eclipse"]]; sun = [r["solar_power_w"] for r in rows if not r["in_eclipse"]]
        self.assertTrue(eclipse and sun)
        self.assertLess(max(eclipse), 1.0); self.assertGreater(max(sun), 10.0)

    def test_orbit_values_physical(self):
        row = self._run(self.sat, 5)[-1]
        self.assertAlmostEqual(row["altitude_km"], 550, delta=15); self.assertTrue(7.3 < row["velocity_kms"] < 7.7)
        self.assertTrue(-90 <= row["latitude"] <= 90 and -180 <= row["longitude"] <= 180)

    def test_thermal_fault_raises_temperature(self):
        nominal = max(r["temp_internal"] for r in self._run(self.sat, 100))
        v = self.sat.to_virtual(); v.scenario = "THERMAL_FAULT"; v.fault_started_unix = 1_800_000_000.0
        t, mx = 1_800_000_000.0, 0
        for _ in range(60 * 30):
            mx = max(mx, step(v, t, 60.0, [])["temp_internal"]); t += 60
        self.assertGreater(mx, nominal + 10)


class EngineTests(SatGuardTestCase):
    def test_tick_stores_documents_and_indexes_exist(self):
        s = SimulationState.load(); s.is_running = True; s.save()
        engine.tick(now=timezone.now() + timedelta(seconds=30), force=True)
        self.assertGreaterEqual(mongo.col(mongo.TELEMETRY).count_documents({"satellite_id": "TST-SAT-01"}), 1)
        self.assertTrue(len(mongo.col(mongo.TELEMETRY).index_information()) >= 2)
        self.assertIsNotNone(store.latest("TST-SAT-01"))

    def test_stopped_simulation_does_not_advance(self):
        s = SimulationState.load(); s.is_running = False; s.save()
        engine.tick(now=timezone.now() + timedelta(seconds=30), force=True)
        self.assertEqual(mongo.col(mongo.TELEMETRY).count_documents({}), 0)

    def test_api_requires_login_and_csv_export(self):
        self.assertEqual(self.client.get("/telemetry/api/latest/").status_code, 401)
        s = SimulationState.load(); s.is_running = True; s.save(); engine.tick(now=timezone.now() + timedelta(seconds=30), force=True)
        self.login(self.analyst)
        r = self.client.get("/telemetry/export.csv?satellite=TST-SAT-01")
        self.assertEqual(r.status_code, 200); self.assertIn("text/csv", r["Content-Type"]); self.assertIn("battery_pct", r.content.decode())

    def test_only_admin_operator_control_simulation(self):
        self.login(self.analyst); self.assertEqual(self.client.post("/telemetry/api/sim/", {"action": "stop"}).status_code, 403)
        self.login(self.operator); self.assertEqual(self.client.post("/telemetry/api/sim/", {"action": "stop"}).status_code, 200)
        self.assertFalse(SimulationState.load().is_running)
