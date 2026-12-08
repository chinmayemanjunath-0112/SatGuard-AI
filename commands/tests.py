from commands import executor
from commands.models import Command
from core.testing import SatGuardTestCase


class CommandTests(SatGuardTestCase):
    def run_cmd(self, ctype, user=None):
        return executor.execute(user or self.operator, self.sat, ctype)

    def reload(self):
        self.sat.refresh_from_db(); return self.sat

    def test_catalog_has_the_eleven_required_commands(self):
        self.assertEqual(len(executor.VALID_TYPES), 11)

    def test_safe_mode_changes_state_and_twin(self):
        c = self.run_cmd("ENTER_SAFE_MODE"); s = self.reload()
        self.assertEqual(c.status, "SUCCESS"); self.assertEqual(s.operating_mode, "SAFE"); self.assertTrue(s.power_saving); self.assertFalse(s.payload_active)
        from digital_twin.services import build_state
        st = build_state(s); self.assertEqual(st["mode"], "SAFE"); self.assertFalse(st["payload_active"])
        self.run_cmd("EXIT_SAFE_MODE"); self.assertEqual(self.reload().operating_mode, "NOMINAL")

    def test_payload_and_power_saving_toggle(self):
        self.run_cmd("DEACTIVATE_PAYLOAD"); self.assertFalse(self.reload().payload_active)
        self.run_cmd("ACTIVATE_PAYLOAD"); self.assertTrue(self.reload().payload_active)
        self.run_cmd("ENABLE_POWER_SAVING"); self.assertTrue(self.reload().power_saving)
        self.run_cmd("DISABLE_POWER_SAVING"); self.assertFalse(self.reload().power_saving)

    def test_command_is_persisted_with_operator_and_result(self):
        c = self.run_cmd("REQUEST_TELEMETRY"); row = Command.objects.get(pk=c.pk)
        self.assertEqual(row.issued_by, self.operator); self.assertTrue(row.result_message); self.assertIsNotNone(row.executed_at)

    def test_precondition_failure_is_recorded_as_rejected(self):
        c = self.run_cmd("EXIT_SAFE_MODE")            # not in safe mode
        self.assertEqual(c.status, "REJECTED"); self.assertEqual(Command.objects.count(), 1)

    def test_restart_clears_matching_fault_only(self):
        self.sat.scenario = "THERMAL_FAULT"; self.sat.save()
        self.run_cmd("RESTART_COMM"); self.assertEqual(self.reload().scenario, "THERMAL_FAULT")
        self.run_cmd("RESTART_POWER"); self.assertEqual(self.reload().scenario, "NOMINAL")

    def test_reboot_clears_fault_and_counts(self):
        self.sat.scenario = "ATTITUDE_FAULT"; self.sat.save(); self.run_cmd("REBOOT"); s = self.reload()
        self.assertEqual(s.scenario, "NOMINAL"); self.assertEqual(s.reboot_count, 1)


class CommandViewTests(SatGuardTestCase):
    def post(self, cmd="ENTER_SAFE_MODE"):
        return self.client.post("/commands/api/execute/", {"satellite": self.sat.pk, "command": cmd})

    def test_operator_and_admin_can_execute(self):
        for u in (self.operator, self.admin):
            self.login(u); r = self.post("ENTER_SAFE_MODE" if u is self.operator else "EXIT_SAFE_MODE")
            self.assertEqual(r.status_code, 200); self.assertTrue(r.json()["ok"])

    def test_request_telemetry_needs_telemetry(self):
        self.login(self.admin); self.assertFalse(self.post("REQUEST_TELEMETRY").json()["ok"])     # nothing stored yet -> rejected, not faked

    def test_analyst_forbidden_and_nothing_recorded(self):
        self.login(self.analyst); self.assertEqual(self.post().status_code, 403); self.assertEqual(Command.objects.count(), 0)

    def test_anonymous_rejected(self):
        self.assertEqual(self.post().status_code, 401)

    def test_unknown_command_400_and_get_not_allowed(self):
        self.login(self.admin); self.assertEqual(self.post("SELF_DESTRUCT").status_code, 400)
        self.assertEqual(self.client.get("/commands/api/execute/").status_code, 405)

    def test_csrf_enforced(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True); c.login(username="t_admin", password="Test-Pass-98765")
        self.assertEqual(c.post("/commands/api/execute/", {"satellite": self.sat.pk, "command": "REBOOT"}).status_code, 403)

    def test_history_filters(self):
        self.login(self.admin); self.post("ENABLE_POWER_SAVING"); self.post("ENTER_SAFE_MODE")
        self.assertContains(self.client.get("/commands/?q=safe"), "Enter safe mode", html=False)
        self.assertEqual(len(self.client.get("/commands/api/history/?satellite=TST-SAT-01").json()["commands"]), 2)
