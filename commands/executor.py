"""Simulated command execution.

Every command only mutates the *simulated* satellite state stored in SQLite
(``Satellite`` / ``SubsystemConfig``); the telemetry simulator, digital twin,
alerts and AI all read that same state. No real spacecraft or hardware link
exists anywhere in this project.

Fault recovery model (documented in docs/ARCHITECTURE.md):
  RESTART_POWER   clears POWER_FAULT, LOAD_SPIKE, THERMAL_FAULT (EPS / heater controller)
  RESTART_COMM    clears COMM_FAULT
  REBOOT          clears every fault, resets OBC and attitude controller
  ENTER_SAFE_MODE sheds load and stabilises attitude but does not clear a fault
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from alerts.engine import info_alert
from core.activity import log_activity
from satellites.models import Satellite, SubsystemConfig
from telemetry import store
from telemetry.engine import log_event

from .models import Command

RESTART_WINDOW_S = 12            # real seconds a subsystem stays in RESTARTING
CLEARS = {
    "RESTART_POWER": {"POWER_FAULT", "LOAD_SPIKE", "THERMAL_FAULT"},
    "RESTART_COMM": {"COMM_FAULT"},
    "REBOOT": {"POWER_FAULT", "LOAD_SPIKE", "THERMAL_FAULT", "COMM_FAULT", "ATTITUDE_FAULT"},
}

# metadata for the UI (group, icon, danger level -> extra warning in the confirm dialog)
CATALOG = [
    {"type": "REQUEST_TELEMETRY", "group": "Telemetry", "icon": "bi-broadcast", "danger": False, "desc": "Take an immediate telemetry snapshot."},
    {"type": "ENTER_SAFE_MODE", "group": "Operating mode", "icon": "bi-shield-exclamation", "danger": True, "desc": "Minimal load, payload off, power saving on, sun-pointing."},
    {"type": "EXIT_SAFE_MODE", "group": "Operating mode", "icon": "bi-shield-check", "danger": False, "desc": "Return to nominal operations."},
    {"type": "ACTIVATE_PAYLOAD", "group": "Payload", "icon": "bi-camera", "danger": False, "desc": "Switch the payload on (adds load)."},
    {"type": "DEACTIVATE_PAYLOAD", "group": "Payload", "icon": "bi-camera-video-off", "danger": False, "desc": "Switch the payload off."},
    {"type": "ENABLE_POWER_SAVING", "group": "Power", "icon": "bi-battery-charging", "danger": False, "desc": "Reduce loads by about 20 %, lower data rate."},
    {"type": "DISABLE_POWER_SAVING", "group": "Power", "icon": "bi-battery-full", "danger": False, "desc": "Restore full-rate operations."},
    {"type": "RESTART_POWER", "group": "Subsystems", "icon": "bi-lightning-charge", "danger": True, "desc": "Reset the EPS; clears power / thermal faults."},
    {"type": "RESTART_COMM", "group": "Subsystems", "icon": "bi-reception-4", "danger": True, "desc": "Reset the radio; link drops briefly."},
    {"type": "RESTART_PAYLOAD", "group": "Subsystems", "icon": "bi-cpu", "danger": False, "desc": "Reset the payload controller."},
    {"type": "REBOOT", "group": "System", "icon": "bi-arrow-repeat", "danger": True, "desc": "Full simulated reboot; clears all faults, resets OBC."},
]
VALID_TYPES = {c["type"] for c in CATALOG}


class CommandError(Exception):
    """Raised for commands the simulated satellite refuses (precondition not met)."""


def _set_subsystem(sat, code, status, restart_until=None):
    SubsystemConfig.objects.filter(satellite=sat, subsystem=code).update(status=status, restart_until=restart_until)


def _clear_fault(sat, command_type):
    cleared = sat.scenario in CLEARS.get(command_type, set())
    if cleared:
        sat.scenario, sat.fault_started_unix = "NOMINAL", None
    return cleared


def _apply(sat, ctype, now):
    """Mutate ``sat`` for ``ctype`` and return a result message; raise CommandError to reject."""
    if sat.status == "OFFLINE":
        raise CommandError("Satellite is offline; no command link available.")
    restart_until = now + timedelta(seconds=RESTART_WINDOW_S)

    if ctype == "REQUEST_TELEMETRY":
        doc = store.latest(sat.satellite_id)
        if not doc:
            raise CommandError("No telemetry available yet; start the simulation.")
        return (f"Telemetry received: battery {doc['battery_pct']:.0f}%, {doc['temp_internal']:.1f} °C, "
                f"link {doc['comm_status']}, mode {doc['operating_mode']}.")
    if ctype == "ENTER_SAFE_MODE":
        if sat.operating_mode == "SAFE":
            raise CommandError("Satellite is already in safe mode.")
        sat.operating_mode, sat.payload_active, sat.power_saving = "SAFE", False, True
        return "Safe mode entered: payload deactivated, power saving enabled, attitude set to sun-pointing."
    if ctype == "EXIT_SAFE_MODE":
        if sat.operating_mode != "SAFE":
            raise CommandError("Satellite is not in safe mode.")
        sat.operating_mode, sat.power_saving = "NOMINAL", False
        return "Safe mode exited: returning to nominal operations (payload remains off until activated)."
    if ctype == "ACTIVATE_PAYLOAD":
        if sat.operating_mode == "SAFE":
            raise CommandError("Payload cannot be activated while in safe mode. Exit safe mode first.")
        if sat.payload_active:
            raise CommandError("Payload is already active.")
        sat.payload_active = True
        return "Payload activated."
    if ctype == "DEACTIVATE_PAYLOAD":
        if not sat.payload_active:
            raise CommandError("Payload is already inactive.")
        sat.payload_active = False
        return "Payload deactivated."
    if ctype == "ENABLE_POWER_SAVING":
        if sat.power_saving:
            raise CommandError("Power-saving mode is already enabled.")
        sat.power_saving = True
        return "Power-saving mode enabled."
    if ctype == "DISABLE_POWER_SAVING":
        if not sat.power_saving:
            raise CommandError("Power-saving mode is already disabled.")
        if sat.operating_mode == "SAFE":
            raise CommandError("Power saving is mandatory in safe mode.")
        sat.power_saving = False
        return "Power-saving mode disabled."
    if ctype == "RESTART_POWER":
        _set_subsystem(sat, "POWER", "RESTARTING", restart_until)
        cleared = _clear_fault(sat, ctype)
        return "Power subsystem restarted; non-essential loads shed during reset." + (" Active power/thermal fault cleared." if cleared else "")
    if ctype == "RESTART_COMM":
        _set_subsystem(sat, "COMM", "RESTARTING", restart_until)
        cleared = _clear_fault(sat, ctype)
        return "Communication subsystem restarting; link will drop briefly." + (" Link degradation fault cleared." if cleared else "")
    if ctype == "RESTART_PAYLOAD":
        if sat.operating_mode == "SAFE":
            raise CommandError("Payload subsystem is held off in safe mode.")
        _set_subsystem(sat, "PAYLOAD", "RESTARTING", restart_until)
        return "Payload subsystem restarting."
    if ctype == "REBOOT":
        for code in ("OBC", "POWER", "COMM", "PAYLOAD", "ADCS"):
            _set_subsystem(sat, code, "RESTARTING" if code != "OBC" else "ONLINE", restart_until if code != "OBC" else None)
        cleared = _clear_fault(sat, ctype)
        sat.operating_mode, sat.reboot_count, sat.last_reboot_at = "NOMINAL", sat.reboot_count + 1, now
        sat.power_saving = False
        return "Satellite rebooted; all subsystems restarting in nominal mode." + (" Active fault cleared." if cleared else "")
    raise CommandError("Unknown command.")


def execute(user, satellite, ctype, request=None):
    """Run a command, persist it (SQLite) and return the Command row.

    Permission checks happen in the view (``execute_commands`` capability); this
    function records the outcome whether the command succeeds or is refused.
    """
    if ctype not in VALID_TYPES:
        raise ValueError(f"Unknown command type: {ctype}")
    now = timezone.now()
    cmd = Command(satellite=satellite, command_type=ctype, issued_by=user)
    with transaction.atomic():
        sat = Satellite.objects.select_for_update().get(pk=satellite.pk)
        try:
            msg = _apply(sat, ctype, now)
            cmd.status, cmd.result_message = "SUCCESS", msg
            if ctype != "REQUEST_TELEMETRY":
                sat.save()
        except CommandError as exc:
            cmd.status, cmd.result_message = "REJECTED", str(exc)
        cmd.executed_at = timezone.now()
        cmd.save()
    label = dict(Command.TYPES)[ctype]
    log_activity(user, "COMMAND", f"{sat.satellite_id}: {label} -> {cmd.status}", request)
    if cmd.status == "SUCCESS":
        if ctype in ("ENTER_SAFE_MODE", "EXIT_SAFE_MODE", "REBOOT", "RESTART_POWER", "RESTART_COMM", "RESTART_PAYLOAD"):
            info_alert(sat, f"Command executed: {label}", cmd.result_message, cmd.executed_at, rule=ctype)
        try:
            log_event("COMMAND", sat.satellite_id, f"{label} by {getattr(user, 'username', '?')}: {cmd.result_message}",
                      command=ctype, user=getattr(user, "username", None), status=cmd.status)
        except Exception:  # noqa: BLE001 - never fail a command because the event log is down
            pass
    return cmd
