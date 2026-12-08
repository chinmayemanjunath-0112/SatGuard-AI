"""SatGuard AI Assistant.

Flow for every question:
  1. *Retrieve* - find the satellite(s) mentioned, pull the relevant facts from the
     databases (latest telemetry, min/max/avg, trend, alerts, anomalies, commands, missions).
  2. *Generate* - send question + retrieved facts to the LLM (server side). If no API key
     is configured, or the provider call fails, use the rule-based demo responder instead.
  3. *Label* - every stored/returned answer records ``source`` = "llm" or "demo" so the UI
     never pretends an external model answered when it did not.
"""
import re
import logging

from django.utils import timezone

from alerts.models import Alert
from commands.models import Command
from core import mongo
from core.mongo import as_utc
from satellites.models import Satellite
from telemetry import store

from . import analysis, llm

log = logging.getLogger("satguard.assistant")

SYSTEM_PROMPT = (
    "You are SATGUARD AI ASSISTANT, an assistant inside a SIMULATED satellite ground-control application "
    "(all data is simulated; there is no real spacecraft). Answer ONLY from the CONTEXT facts supplied. "
    "If the context does not contain the answer, say so plainly - never invent telemetry, alerts or missions. "
    "Be concise (under 200 words), use units, and when asked 'why', reason from the numbers given "
    "(solar output vs load, eclipse, temperatures, alerts). Suggest next investigation steps when relevant."
)

INTENTS = {
    "health": ["health", "status", "condition", "how is", "how's"],
    "battery": ["battery", "voltage", "charge", "power", "solar", "eclipse"],
    "thermal": ["thermal", "temperature", "temp", "heat", "hot", "cold"],
    "comm": ["communication", "comm", "signal", "link", "contact", "downlink", "uplink", "ground station"],
    "attitude": ["attitude", "roll", "pitch", "yaw", "pointing", "spin"],
    "anomaly": ["anomal", "subsystem", "isolation", "ml "],
    "alert": ["alert", "warning", "critical"],
    "command": ["command", "safe mode", "reboot", "operator"],
    "mission": ["mission", "compare", "objective"],
    "summary": ["summar", "today", "overview", "report"],
}


def detect_intents(q):
    ql = q.lower() + " "
    return {k for k, words in INTENTS.items() if any(w in ql for w in words)}


def find_satellite(question, default=None):
    q = question.upper()
    for s in Satellite.objects.all():
        if s.satellite_id in q or s.name.upper() in q:
            return s
    m = re.search(r"SAT[-\s]?(\d+)", q)
    if m:
        s = Satellite.objects.filter(satellite_id__endswith=m.group(1).zfill(2)).first()
        if s:
            return s
    return default


def _fmt(v, nd=1):
    return "n/a" if v is None else f"{v:.{nd}f}"


def gather_facts(question, sat):
    """Retrieve the data relevant to the question. Returns (facts dict, context text)."""
    intents = detect_intents(question)
    facts = {"intents": intents, "satellite": sat}
    lines = []
    if sat is None:
        return facts, "No satellite is selected or mentioned."
    doc = store.latest(sat.satellite_id)
    ana = analysis.latest_analysis(sat.satellite_id) if doc else None
    facts.update(doc=doc, analysis=ana)
    lines.append(f"SATELLITE {sat.satellite_id} '{sat.name}': status {sat.status}, mode {sat.operating_mode}, power saving {sat.power_saving}, "
                 f"payload active {sat.payload_active}, health score {sat.health_score:.0f}/100, scenario {sat.scenario}, orbit {sat.altitude_km:.0f} km / {sat.inclination_deg:.1f} deg.")
    lines.append(f"Thresholds: battery V warn {sat.battery_voltage_warn} crit {sat.battery_voltage_crit}; temp warn {sat.temp_warn} crit {sat.temp_crit}; power warn {sat.power_warn_w} W.")
    if doc:
        lines.append(
            f"LATEST TELEMETRY ({as_utc(doc['timestamp']):%Y-%m-%d %H:%M:%S} UTC): battery {doc['battery_pct']}% / {doc['battery_voltage']} V, bus current {doc['current_a']} A, "
            f"consumption {doc['power_consumption_w']} W, solar {doc['solar_power_w']} W ({'ECLIPSE' if doc['in_eclipse'] else 'sunlit'}), "
            f"temps internal {doc['temp_internal']} / external {doc['temp_external']} / battery {doc['temp_battery']} C, "
            f"link {doc['comm_status']} signal {doc['signal_strength_dbm']} dBm SNR {doc['snr_db']} dB rate {doc['data_rate_kbps']} kbps station '{doc.get('ground_station') or 'none'}', "
            f"altitude {doc['altitude_km']} km, velocity {doc['velocity_kms']} km/s, lat/lon {doc['latitude']}/{doc['longitude']}, "
            f"attitude roll {doc['roll']} pitch {doc['pitch']} yaw {doc['yaw']} deg, angular velocity {doc['angular_velocity']} deg/s.")
        start, end = store.parse_range("1h", sat.satellite_id)
        recent = store.query_range(sat.satellite_id, start, end, fields=["battery_voltage", "battery_pct", "solar_power_w", "power_consumption_w", "temp_internal", "signal_strength_dbm", "in_eclipse", "comm_status"])
        facts["recent"] = recent
        if recent:
            def mm(k):
                s = store.stats_for(recent, k)
                return f"{k} min {s['min']} avg {s['avg']} max {s['max']}"
            lines.append("LAST HOUR STATS: " + "; ".join(mm(k) for k in ("battery_voltage", "battery_pct", "power_consumption_w", "solar_power_w", "temp_internal")))
            first, last = recent[0], recent[-1]
            sunlit = [d for d in recent if not d["in_eclipse"]]
            facts["trend"] = {"dv": round(last["battery_voltage"] - first["battery_voltage"], 3), "dpct": round(last["battery_pct"] - first["battery_pct"], 2),
                              "eclipse_frac": round(1 - len(sunlit) / len(recent), 2),
                              "avg_solar_sunlit": round(sum(d["solar_power_w"] for d in sunlit) / len(sunlit), 1) if sunlit else None,
                              "avg_load": round(sum(d["power_consumption_w"] for d in recent) / len(recent), 1)}
            lines.append(f"BATTERY TREND (last hour): voltage change {facts['trend']['dv']:+} V, charge change {facts['trend']['dpct']:+}%, eclipse fraction {facts['trend']['eclipse_frac']:.0%}, "
                         f"average sunlit solar {facts['trend']['avg_solar_sunlit']} W vs average load {facts['trend']['avg_load']} W.")
    if ana:
        lines.append(f"LATEST ML ANALYSIS: score {ana['anomaly_score']} (threshold {ana['threshold']}), anomaly={ana['is_anomaly']}, subsystem {ana.get('subsystem')}, "
                     f"subsystem health {ana['subsystem_health']}, top deviations {[(p['parameter'], p['z']) for p in ana['top_parameters']]}.")
    alerts = list(Alert.objects.filter(satellite=sat).exclude(status="RESOLVED").order_by("-last_seen")[:6])
    facts["alerts"] = alerts
    lines.append("OPEN ALERTS: " + ("; ".join(f"[{a.severity}] {a.title} - {a.message}" for a in alerts) if alerts else "none"))
    if "thermal" in intents or "alert" in intents:
        last_t = Alert.objects.filter(satellite=sat, category="THERMAL").order_by("-first_seen").first()
        facts["thermal_alert"] = last_t
        lines.append("LATEST THERMAL ALERT: " + (f"[{last_t.severity}/{last_t.status}] {last_t.title} - {last_t.message} (first seen {last_t.first_seen:%Y-%m-%d %H:%M} UTC, {last_t.occurrences} samples)" if last_t else "none on record"))
    if "anomaly" in intents or "health" in intents or "summary" in intents:
        hist = analysis.anomaly_history(sat.satellite_id, limit=5)
        counts_sat = analysis.anomaly_counts_by_subsystem(sat.satellite_id)
        counts_fleet = analysis.anomaly_counts_by_subsystem(None)
        facts["counts_sat"], facts["counts_fleet"] = counts_sat, counts_fleet
        lines.append(f"ANOMALY COUNTS (all stored history) for {sat.satellite_id} by subsystem: {counts_sat}; whole fleet: {counts_fleet}.")
        lines.append("RECENT ANOMALIES: " + ("; ".join(f"{as_utc(h['timestamp']):%m-%d %H:%M} {h.get('subsystem')} score {h['anomaly_score']}" for h in hist) if hist else "none"))
    if "command" in intents or "health" in intents:
        cmds = list(Command.objects.filter(satellite=sat).select_related("issued_by")[:5])
        facts["commands"] = cmds
        lines.append("RECENT COMMANDS: " + ("; ".join(f"{c.issued_at:%m-%d %H:%M} {c.get_command_type_display()} by {c.issued_by.username if c.issued_by else '-'} -> {c.status}" for c in cmds) if cmds else "none"))
    if "mission" in intents or "summary" in intents:
        from missions.analytics import metrics_as_text, period_metrics
        from missions.models import Mission

        missions = list(Mission.objects.select_related("satellite").order_by("-start_time")[:2]) if "mission" in intents else []
        facts["missions"] = missions
        for ms in missions:
            m = period_metrics(ms.satellite, ms.start_time, ms.window_end, 60)
            facts.setdefault("mission_metrics", []).append((ms, m))
            lines.append(f"MISSION {ms.code} '{ms.name}' ({ms.status}), objective: {ms.objective}\n" + metrics_as_text(ms.satellite, ms.code, m))
        if "summary" in intents:
            from datetime import timedelta
            end = mongo.utcnow()
            m = period_metrics(sat, end - timedelta(hours=24), end, 60)
            facts["day"] = m
            lines.append(metrics_as_text(sat, "LAST 24 HOURS", m))
    return facts, "\n".join(lines)


# ----------------------------------------------------------------------------- demo mode
def demo_answer(question, facts):
    """Small rule-based responder built from the SAME retrieved facts (no external AI)."""
    sat, doc, ana, intents = facts["satellite"], facts.get("doc"), facts.get("analysis"), facts["intents"]
    if sat is None:
        return "Select a satellite in the top bar (or name one, e.g. ECE-SAT-01) and ask again."
    if doc is None:
        return f"{sat.satellite_id} has no telemetry yet. Start the simulation and ask again."
    out = []
    t = facts.get("trend")
    if "mission" in intents and facts.get("mission_metrics"):
        from missions.analytics import metrics_as_text

        out.append("Comparison of the two most recent missions (from stored data):")
        for ms, m in facts["mission_metrics"]:
            out.append(f"- {ms.code} ({ms.status}) on {ms.satellite.satellite_id}: " + (
                f"avg power {m['power']['avg_w']} W, battery min {m['battery']['min_pct']}%, avg health {m['health']['avg']}, "
                f"{m['anomalies']['count']} anomalies, {m['commands']['total']} commands." if m["samples"] else "no telemetry stored in its window."))
        return "\n".join(out)
    if "summary" in intents and facts.get("day") is not None:
        m = facts["day"]
        if not m["samples"]:
            return f"No telemetry stored for {sat.satellite_id} in the last 24 hours."
        return (f"Last 24 hours for {sat.satellite_id} ({m['samples']} samples): battery {m['battery']['min_pct']}-{m['battery']['max_pct']}%, "
                f"average consumption {m['power']['avg_w']} W, internal temperature {m['thermal']['min_internal']} to {m['thermal']['max_internal']} C, "
                f"in ground contact {m['comm']['contact_pct']}% of the time, average health {m['health']['avg']}, {m['anomalies']['count']} ML-flagged samples, "
                f"{m['commands']['total']} commands, {m['alerts']['critical']} critical / {m['alerts']['warning']} warning alerts.")
    if "anomaly" in intents and ("subsystem" in question.lower()):
        c = facts.get("counts_fleet") or {}
        if c and sum(c.values()):
            top = max(c, key=c.get)
            return f"Across the fleet the ML detector has flagged most anomalies in the {top} subsystem: {c}. For {sat.satellite_id}: {facts.get('counts_sat')}."
        return "The ML detector has not flagged any anomalies in the stored history."
    if ("thermal" in intents) and facts.get("thermal_alert") is not None or ("thermal" in intents and "alert" in intents):
        a = facts.get("thermal_alert")
        return (f"Latest thermal alert for {sat.satellite_id}: [{a.severity}/{a.status}] {a.title}. {a.message} First seen {a.first_seen:%Y-%m-%d %H:%M} UTC, confirmed by {a.occurrences} samples. "
                f"Internal temperature is now {doc['temp_internal']} C (limits {sat.temp_warn:.0f}/{sat.temp_crit:.0f} C). A thermal rise with normal load usually means a heater/controller fault: try 'Restart power subsystem'."
                if a else f"No thermal alerts on record for {sat.satellite_id}. Internal temperature is {doc['temp_internal']} C.")
    if "battery" in intents and t and ("why" in question.lower() or "decreas" in question.lower() or "drop" in question.lower()):
        reasons = []
        if t["eclipse_frac"] > 0.3:
            reasons.append(f"the satellite spent {t['eclipse_frac']:.0%} of the last hour in eclipse (no solar input)")
        if t["avg_solar_sunlit"] is not None and sat.solar_max_w and t["avg_solar_sunlit"] < 0.6 * sat.solar_max_w:
            reasons.append(f"sunlit solar output is only {t['avg_solar_sunlit']} W vs {sat.solar_max_w:.0f} W peak (possible array degradation)")
        if t["avg_load"] > sat.power_warn_w * 0.8:
            reasons.append(f"average load is high at {t['avg_load']} W")
        verdict = "; ".join(reasons) if reasons else "no abnormal cause is visible - the variation matches the normal eclipse/sunlight charge cycle"
        return (f"Battery voltage change over the last hour: {t['dv']:+} V ({t['dpct']:+}% charge). Likely contributors: {verdict}. "
                f"Currently {doc['battery_pct']}% at {doc['battery_voltage']} V while consuming {doc['power_consumption_w']} W and generating {doc['solar_power_w']} W.")
    if "battery" in intents:
        return (f"Power subsystem of {sat.satellite_id}: solar array (peak {sat.solar_max_w:.0f} W) charges a {sat.battery_capacity_wh:.0f} Wh Li-ion pack; the bus draws power for the OBC, ADCS, radio and payload. "
                f"Right now: battery {doc['battery_pct']}% / {doc['battery_voltage']} V, load {doc['power_consumption_w']} W, solar {doc['solar_power_w']} W ({'eclipse' if doc['in_eclipse'] else 'sunlit'}). "
                f"Power health score: {(ana or {}).get('subsystem_health', {}).get('POWER', 'n/a')}.")
    if "comm" in intents:
        return (f"Communication status of {sat.satellite_id}: {doc['comm_status']}" + (f" via station {doc['ground_station']}" if doc.get("ground_station") else " (no station in view - normal loss of signal between passes)") +
                f". Signal {doc['signal_strength_dbm']} dBm, SNR {doc['snr_db']} dB, data rate {doc['data_rate_kbps']} kbps. (All communication is simulated.)")
    if "thermal" in intents:
        return f"Thermal: internal {doc['temp_internal']} C, external {doc['temp_external']} C, battery {doc['temp_battery']} C (internal limits {sat.temp_warn:.0f}/{sat.temp_crit:.0f} C). Thermal health {(ana or {}).get('subsystem_health', {}).get('THERMAL', 'n/a')}."
    if "attitude" in intents:
        return f"Attitude of {sat.satellite_id}: roll {doc['roll']}°, pitch {doc['pitch']}°, yaw {doc['yaw']}°, angular velocity {doc['angular_velocity']} °/s ({'sun-pointing safe mode' if sat.operating_mode == 'SAFE' else 'nadir pointing'})."
    s = analysis.health_summary(sat, doc, ana, facts.get("alerts", []))
    return s["text"] + ("\nSuggested steps: " + " ".join(f"{i + 1}) {x}" for i, x in enumerate(s["steps"])) if s["steps"] else "")


# ----------------------------------------------------------------------------- chat API
def save_message(user, role, content, **extra):
    doc = {"user_id": user.pk, "conversation_id": f"user-{user.pk}", "role": role, "content": content, "timestamp": mongo.utcnow()}
    doc.update(extra)
    mongo.col(mongo.CONVERSATIONS).insert_one(doc)
    return doc


def history(user, limit=60):
    docs = list(mongo.col(mongo.CONVERSATIONS).find({"user_id": user.pk}).sort("timestamp", -1).limit(limit))[::-1]
    return [mongo.clean(d) for d in docs]


def clear_history(user):
    return mongo.col(mongo.CONVERSATIONS).delete_many({"user_id": user.pk}).deleted_count


def ask(user, question, default_sat=None):
    """Answer a question. Returns dict(content, source, provider, model, fallback_reason)."""
    question = question.strip()
    sat = find_satellite(question, default_sat)
    facts, context = gather_facts(question, sat)
    prior = [{"role": m["role"], "content": m["content"]} for m in history(user, 8)]
    save_message(user, "user", question, satellite_id=sat.satellite_id if sat else None)
    source, provider, model, reason = "demo", None, None, None
    if llm.is_configured():
        try:
            msgs = prior + [{"role": "user", "content": f"CONTEXT (retrieved from the SatGuard databases at {timezone.now():%Y-%m-%d %H:%M} UTC):\n{context}\n\nQUESTION: {question}"}]
            content = llm.complete(SYSTEM_PROMPT, msgs)
            source, provider, model = "llm", llm.provider_info()["provider"], llm.model_name()
        except llm.LLMError as exc:
            log.warning("LLM call failed, using demo mode: %s", exc)
            reason = str(exc)
            content = demo_answer(question, facts)
    else:
        reason = "No LLM_API_KEY configured."
        content = demo_answer(question, facts)
    save_message(user, "assistant", content, source=source, provider=provider, model=model, fallback_reason=reason,
                 satellite_id=sat.satellite_id if sat else None)
    return {"content": content, "source": source, "provider": provider, "model": model, "fallback_reason": reason,
            "satellite": sat.satellite_id if sat else None}


def summarize_text(facts_text, instruction="Write a concise mission summary."):
    """LLM (or demo) narrative from an already-computed fact sheet. Returns (text, source)."""
    if llm.is_configured():
        try:
            return llm.complete(SYSTEM_PROMPT, [{"role": "user", "content": f"{instruction}\n\nFACTS:\n{facts_text}"}], 600), "llm"
        except llm.LLMError as exc:
            log.warning("LLM summary failed, using demo mode: %s", exc)
    return demo_summary(facts_text), "demo"


def demo_summary(facts_text):
    """Deterministic narrative that simply restates the stored facts (labelled 'demo')."""
    lines = [ln for ln in facts_text.split("\n") if ln.strip()]
    if len(lines) == 1:
        return lines[0]
    return "Summary generated from stored data (demo mode, no external AI):\n" + "\n".join(lines)
