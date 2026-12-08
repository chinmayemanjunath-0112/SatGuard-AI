"""Alert generation from telemetry + ML results, with de-duplication.

Rules turn each telemetry sample into a set of *active conditions*
(rule -> severity). ``process_sample`` then reconciles them with stored alerts:

* condition active, alert already OPEN/ACK  -> update the SAME alert
  (last_seen, occurrences++, escalate severity if worse). No duplicates.
* condition active, no open alert           -> create one, unless the operator
  manually resolved the same rule less than ALERT_COOLDOWN_SECONDS ago (suppressed)
  or it auto-resolved within the cooldown (the alert is re-opened = flapping guard).
* condition inactive for ALERT_CLEAR_SAMPLES consecutive samples -> auto-resolve.
"""
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings

from .models import Alert

RANK = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}
ML_PERSIST_SAMPLES = 2        # consecutive anomalous samples before an ML alert is raised
ML_CRITICAL_SAMPLES = 6


@dataclass
class Condition:
    rule: str
    category: str
    severity: str
    title: str
    message: str
    parameter: str = ""
    value: float | None = None
    threshold: float | None = None


def evaluate_conditions(sat, doc, analysis=None, streak=0):
    """Return {rule: Condition} for everything currently out of limits."""
    c = {}

    def add(rule, category, severity, title, message, parameter="", value=None, threshold=None):
        c[rule] = Condition(rule, category, severity, title, message, parameter, value, threshold)

    v = doc["battery_voltage"]
    if v < sat.battery_voltage_crit:
        add("BATTERY_VOLTAGE", "POWER", "CRITICAL", "Battery voltage critically low", f"Battery voltage {v:.2f} V is below the critical limit {sat.battery_voltage_crit:.2f} V.", "battery_voltage", v, sat.battery_voltage_crit)
    elif v < sat.battery_voltage_warn:
        add("BATTERY_VOLTAGE", "POWER", "WARNING", "Battery voltage low", f"Battery voltage {v:.2f} V is below the warning limit {sat.battery_voltage_warn:.2f} V.", "battery_voltage", v, sat.battery_voltage_warn)

    pct = doc["battery_pct"]
    if pct < 10:
        add("BATTERY_LEVEL", "POWER", "CRITICAL", "Battery charge critically low", f"Battery at {pct:.1f}% (limit 10%).", "battery_pct", pct, 10)
    elif pct < 20:
        add("BATTERY_LEVEL", "POWER", "WARNING", "Battery charge low", f"Battery at {pct:.1f}% (limit 20%).", "battery_pct", pct, 20)

    t = doc["temp_internal"]
    if t > sat.temp_crit:
        add("TEMP_INTERNAL", "THERMAL", "CRITICAL", "Internal temperature critical", f"Internal temperature {t:.1f} °C exceeds the critical limit {sat.temp_crit:.0f} °C.", "temp_internal", t, sat.temp_crit)
    elif t > sat.temp_warn:
        add("TEMP_INTERNAL", "THERMAL", "WARNING", "Internal temperature high", f"Internal temperature {t:.1f} °C exceeds the warning limit {sat.temp_warn:.0f} °C.", "temp_internal", t, sat.temp_warn)
    elif t < -10:
        add("TEMP_INTERNAL", "THERMAL", "WARNING", "Internal temperature low", f"Internal temperature {t:.1f} °C is below -10 °C.", "temp_internal", t, -10)

    tb = doc["temp_battery"]
    if tb > sat.temp_crit:
        add("TEMP_BATTERY", "THERMAL", "CRITICAL", "Battery temperature critical", f"Battery temperature {tb:.1f} °C exceeds {sat.temp_crit:.0f} °C.", "temp_battery", tb, sat.temp_crit)
    elif tb > sat.temp_warn:
        add("TEMP_BATTERY", "THERMAL", "WARNING", "Battery temperature high", f"Battery temperature {tb:.1f} °C exceeds {sat.temp_warn:.0f} °C.", "temp_battery", tb, sat.temp_warn)

    p = doc["power_consumption_w"]
    if p > sat.power_warn_w * 1.25:
        add("POWER_DRAW", "POWER", "CRITICAL", "Abnormal power consumption", f"Consumption {p:.1f} W far exceeds the {sat.power_warn_w:.0f} W limit.", "power_consumption_w", p, sat.power_warn_w * 1.25)
    elif p > sat.power_warn_w:
        add("POWER_DRAW", "POWER", "WARNING", "High power consumption", f"Consumption {p:.1f} W exceeds the {sat.power_warn_w:.0f} W limit.", "power_consumption_w", p, sat.power_warn_w)

    if not doc["in_eclipse"] and sat.solar_max_w:
        ratio = doc["solar_power_w"] / sat.solar_max_w
        if ratio < 0.4:
            add("SOLAR_OUTPUT", "POWER", "CRITICAL", "Solar array output severely reduced", f"Sunlit array delivers {doc['solar_power_w']:.1f} W ({ratio:.0%} of peak).", "solar_power_w", doc["solar_power_w"], 0.4 * sat.solar_max_w)
        elif ratio < 0.6:
            add("SOLAR_OUTPUT", "POWER", "WARNING", "Solar array output reduced", f"Sunlit array delivers {doc['solar_power_w']:.1f} W ({ratio:.0%} of peak).", "solar_power_w", doc["solar_power_w"], 0.6 * sat.solar_max_w)

    if doc["comm_status"] == "LOST":
        if not doc.get("comm_restart"):   # a commanded restart is expected, not an alarm
            add("COMM_LOSS", "COMM", "CRITICAL", "Communication lost", "Communication subsystem is not responding (not a normal loss-of-signal).", "comm_status")
    elif doc["comm_status"] in ("CONNECTED", "DEGRADED"):
        res = doc["signal_residual_db"]
        if res < -2 * sat.signal_residual_warn_db:
            add("SIGNAL_DETERIORATION", "COMM", "CRITICAL", "Severe signal deterioration", f"Signal is {abs(res):.1f} dB below the link-budget prediction.", "signal_residual_db", res, -2 * sat.signal_residual_warn_db)
        elif res < -sat.signal_residual_warn_db:
            add("SIGNAL_DETERIORATION", "COMM", "WARNING", "Signal deterioration", f"Signal is {abs(res):.1f} dB below the link-budget prediction.", "signal_residual_db", res, -sat.signal_residual_warn_db)

    att = max(abs(doc["roll"]), abs(doc["pitch"]), abs(doc["yaw"]))
    if att > 2 * sat.attitude_warn_deg:
        add("ATTITUDE_ERROR", "ATTITUDE", "CRITICAL", "Attitude error critical", f"Pointing error {att:.1f}° (limit {2 * sat.attitude_warn_deg:.0f}°).", "attitude", att, 2 * sat.attitude_warn_deg)
    elif att > sat.attitude_warn_deg:
        add("ATTITUDE_ERROR", "ATTITUDE", "WARNING", "Unexpected attitude change", f"Pointing error {att:.1f}° exceeds {sat.attitude_warn_deg:.0f}°.", "attitude", att, sat.attitude_warn_deg)

    if analysis and streak >= ML_PERSIST_SAMPLES:
        top = analysis["top_parameters"][0] if analysis["top_parameters"] else None
        desc = f"{top['parameter'].replace('_', ' ')} = {top['value']} ({top['z']:+.1f} σ)" if top else "multivariate pattern"
        sev = "CRITICAL" if streak >= ML_CRITICAL_SAMPLES else "WARNING"
        add("ML_ANOMALY", "ANOMALY", sev, f"ML anomaly detected ({analysis.get('subsystem') or 'telemetry'})",
            f"Isolation Forest flagged {streak} consecutive samples (score {analysis['anomaly_score']:.2f}); main deviation: {desc}.",
            top["parameter"] if top else "", analysis["anomaly_score"], analysis["threshold"])
    return c


def process_sample(sat, doc, analysis=None):
    """Reconcile alerts with one sample. Updates ``sat.anomaly_streak`` (caller saves sat)."""
    ts = doc["timestamp"]
    if analysis and analysis["is_anomaly"]:
        sat.anomaly_streak += 1
    else:
        sat.anomaly_streak = 0
    active = evaluate_conditions(sat, doc, analysis, sat.anomaly_streak)
    cooldown = timedelta(seconds=settings.ALERT_COOLDOWN_SECONDS)
    open_by_rule = {a.rule: a for a in Alert.objects.filter(satellite=sat).exclude(status="RESOLVED").exclude(rule__startswith="EVENT_")}
    created, updated, resolved = [], [], []

    for rule, cond in active.items():
        existing = open_by_rule.get(rule)
        if existing:
            existing.last_seen = ts
            existing.occurrences += 1
            existing.clear_count = 0
            existing.value = cond.value
            if RANK[cond.severity] > RANK[existing.severity]:   # escalate, never duplicate
                existing.severity = cond.severity
                existing.title, existing.message = cond.title, cond.message
                if existing.status == "ACKNOWLEDGED":
                    existing.status = "OPEN"                       # worse than what was acknowledged
            existing.save(update_fields=["last_seen", "occurrences", "clear_count", "value", "severity", "title", "message", "status"])
            updated.append(existing)
            continue
        recent = Alert.objects.filter(satellite=sat, rule=rule, status="RESOLVED", resolved_at__gte=ts - cooldown).order_by("-resolved_at").first()
        if recent:
            if recent.auto_resolved:       # flapping: re-open the same alert instead of creating a new one
                recent.status, recent.resolved_at, recent.auto_resolved = "OPEN", None, False
                recent.severity, recent.last_seen, recent.clear_count = cond.severity, ts, 0
                recent.occurrences += 1
                recent.save()
                updated.append(recent)
            continue                       # manually resolved: stay quiet during the cooldown
        created.append(Alert.objects.create(
            satellite=sat, rule=rule, dedupe_key=f"{sat.satellite_id}:{rule}", category=cond.category,
            severity=cond.severity, title=cond.title, message=cond.message, parameter=cond.parameter,
            value=cond.value, threshold=cond.threshold, first_seen=ts, last_seen=ts))

    for rule, alert in open_by_rule.items():
        if rule in active:
            continue
        alert.clear_count += 1
        if alert.clear_count >= settings.ALERT_CLEAR_SAMPLES:
            alert.status, alert.resolved_at, alert.auto_resolved = "RESOLVED", ts, True
            alert.save(update_fields=["clear_count", "status", "resolved_at", "auto_resolved"])
            resolved.append(alert)
        else:
            alert.save(update_fields=["clear_count"])
    return {"created": created, "updated": updated, "resolved": resolved}


def info_alert(sat, title, message, ts, rule="EVENT"):
    """One-off information alert (e.g. a command changed the satellite mode)."""
    return Alert.objects.create(
        satellite=sat, rule=f"EVENT_{rule}", dedupe_key=f"{sat.satellite_id}:EVENT_{rule}:{int(ts.timestamp())}",
        category="SYSTEM", severity="INFO", title=title, message=message, first_seen=ts, last_seen=ts)
