"""Dashboard numbers. Everything is computed from SQLite / MongoDB records - no hardcoded values."""
from collections import defaultdict

from django.db.models import Avg

from ai_engine import analysis
from alerts.models import Alert
from commands.models import Command
from core import mongo
from core.mongo import as_utc, clean
from missions.models import Mission
from satellites.models import Satellite
from telemetry import store


def fleet_overview(series_points=40):
    sats = list(Satellite.objects.all())
    sev = defaultdict(list)
    for a in Alert.objects.exclude(status="RESOLVED").values("satellite_id", "severity"):
        sev[a["satellite_id"]].append(a["severity"])
    cards, series = [], {}
    levels = {}
    for s in sats:
        level = s.status_level(sev.get(s.pk, []))
        levels[s.pk] = level
        doc = store.latest(s.satellite_id) if s.status != "OFFLINE" else None
        cards.append({
            "pk": s.pk, "satellite_id": s.satellite_id, "name": s.name, "status": s.status, "level": level,
            "mode": s.operating_mode, "health": round(s.health_score, 1) if s.status != "OFFLINE" else None,
            "battery_pct": doc["battery_pct"] if doc else None, "temp_internal": doc["temp_internal"] if doc else None,
            "signal_dbm": doc["signal_strength_dbm"] if doc else None, "comm_status": doc["comm_status"] if doc else None,
            "altitude_km": doc["altitude_km"] if doc else s.altitude_km, "open_alerts": len(sev.get(s.pk, [])),
            "in_eclipse": doc["in_eclipse"] if doc else None, "timestamp": as_utc(doc["timestamp"]).isoformat() if doc else None,
        })
        if doc:
            pts = store.latest_n(s.satellite_id, series_points)
            series[s.satellite_id] = {"labels": [as_utc(d["timestamp"]).strftime("%H:%M:%S") for d in pts],
                                      "battery": [d["battery_pct"] for d in pts], "temp": [d["temp_internal"] for d in pts]}
    online = [s for s in sats if s.status != "OFFLINE"]
    stats = {
        "total": len(sats),
        "active": sum(1 for s in sats if s.status == "ACTIVE"),
        "standby": sum(1 for s in sats if s.status == "STANDBY"),
        "warning": sum(1 for lv in levels.values() if lv in ("WARNING", "CRITICAL_WARNING", "CRITICAL")),
        "offline": sum(1 for s in sats if s.status == "OFFLINE"),
        "fleet_health": round(sum(s.health_score for s in online) / len(online), 1) if online else None,
        "active_missions": Mission.objects.filter(status="ACTIVE").count(),
        "active_alerts": Alert.objects.exclude(status="RESOLVED").count(),
        "critical_alerts": Alert.objects.exclude(status="RESOLVED").filter(severity="CRITICAL").count(),
    }
    return {"stats": stats, "cards": cards, "series": series}


def recent_activity():
    cmds = [{"id": c.pk, "satellite": c.satellite.satellite_id, "command": c.get_command_type_display(), "status": c.status,
             "operator": c.issued_by.username if c.issued_by else "-", "time": c.issued_at.isoformat()}
            for c in Command.objects.select_related("satellite", "issued_by")[:7]]
    alerts = [{"id": a.pk, "satellite": a.satellite.satellite_id, "severity": a.severity, "status": a.status, "title": a.title,
               "time": a.last_seen.isoformat()} for a in Alert.objects.select_related("satellite").exclude(status="RESOLVED").order_by("-last_seen")[:7]]
    anomalies = [{"satellite": h["satellite_id"], "subsystem": h.get("subsystem"), "score": h["anomaly_score"], "time": as_utc(h["timestamp"]).isoformat(),
                  "parameter": h["top_parameters"][0]["parameter"] if h["top_parameters"] else None} for h in analysis.anomaly_history(None, limit=6)]
    events = [clean(e) for e in mongo.col(mongo.EVENTS).find().sort("timestamp", -1).limit(6)]
    missions = [{"id": m.pk, "code": m.code, "name": m.name, "status": m.status, "satellite": m.satellite.satellite_id,
                 "start": m.start_time.isoformat()} for m in Mission.objects.select_related("satellite").order_by("-start_time")[:5]]
    return {"commands": cmds, "alerts": alerts, "anomalies": anomalies, "events": events, "missions": missions}
