"""Mission / period analytics computed ONLY from stored data (MongoDB telemetry + analysis,
SQLite commands and alerts). Nothing is estimated or invented: an empty window yields
``samples == 0`` and the UI says so."""
from alerts.models import Alert
from commands.models import Command
from core import mongo
from core.mongo import as_utc
from telemetry import store

FIELDS = ["battery_pct", "battery_voltage", "power_consumption_w", "solar_power_w", "temp_internal", "temp_battery",
          "signal_strength_dbm", "snr_db", "comm_status", "data_rate_kbps", "in_eclipse", "operating_mode"]


def _avg(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


def period_metrics(sat, start, end, series_points=240):
    docs = store.query_range(sat.satellite_id, start, end, fields=FIELDS, limit=100000)
    analyses = list(mongo.col(mongo.ANOMALY).find(
        {"satellite_id": sat.satellite_id, "timestamp": {"$gte": start, "$lte": end}},
        {"timestamp": 1, "health_score": 1, "is_anomaly": 1, "subsystem": 1, "anomaly_score": 1}).sort("timestamp", 1).limit(100000))
    contact = [d for d in docs if d["comm_status"] in ("CONNECTED", "DEGRADED")]
    anomalies = [a for a in analyses if a["is_anomaly"]]
    by_sub = {"POWER": 0, "THERMAL": 0, "COMM": 0, "ATTITUDE": 0}
    for a in anomalies:
        if a.get("subsystem") in by_sub:
            by_sub[a["subsystem"]] += 1
    cmds = Command.objects.filter(satellite=sat, issued_at__gte=start, issued_at__lte=end)
    alerts = Alert.objects.filter(satellite=sat, first_seen__gte=start, first_seen__lte=end).exclude(severity="INFO")
    health = [a["health_score"] for a in analyses]
    m = {
        "samples": len(docs), "start": start, "end": end,
        "hours": round((end - start).total_seconds() / 3600, 2),
        "power": {"avg_w": _avg(d["power_consumption_w"] for d in docs),
                  "max_w": max((d["power_consumption_w"] for d in docs), default=None),
                  "avg_solar_w": _avg(d["solar_power_w"] for d in docs)},
        "battery": {"avg_pct": _avg(d["battery_pct"] for d in docs), "min_pct": min((d["battery_pct"] for d in docs), default=None),
                    "max_pct": max((d["battery_pct"] for d in docs), default=None),
                    "start_pct": docs[0]["battery_pct"] if docs else None, "end_pct": docs[-1]["battery_pct"] if docs else None,
                    "min_voltage": min((d["battery_voltage"] for d in docs), default=None)},
        "thermal": {"avg_internal": _avg(d["temp_internal"] for d in docs), "max_internal": max((d["temp_internal"] for d in docs), default=None),
                    "min_internal": min((d["temp_internal"] for d in docs), default=None),
                    "max_battery": max((d["temp_battery"] for d in docs), default=None)},
        "comm": {"contact_samples": len(contact), "contact_pct": round(100 * len(contact) / len(docs), 1) if docs else None,
                 "avg_signal_dbm": _avg(d["signal_strength_dbm"] for d in contact), "avg_snr_db": _avg(d["snr_db"] for d in contact),
                 "avg_rate_kbps": _avg(d["data_rate_kbps"] for d in contact),
                 "degraded_pct": round(100 * sum(1 for d in contact if d["comm_status"] == "DEGRADED") / len(contact), 1) if contact else None},
        "health": {"avg": _avg(health), "min": min(health, default=None), "end": health[-1] if health else None},
        "anomalies": {"count": len(anomalies), "by_subsystem": by_sub,
                      "pct": round(100 * len(anomalies) / len(analyses), 2) if analyses else None},
        "commands": {"total": cmds.count(), "success": cmds.filter(status="SUCCESS").count(),
                     "rejected": cmds.filter(status="REJECTED").count(),
                     "list": [{"time": c.issued_at, "command": c.get_command_type_display(), "status": c.status,
                               "operator": c.issued_by.username if c.issued_by else "-"} for c in cmds.select_related("issued_by")[:25]]},
        "alerts": {"critical": alerts.filter(severity="CRITICAL").count(), "warning": alerts.filter(severity="WARNING").count(),
                   "list": [{"time": a.first_seen, "severity": a.severity, "title": a.title, "status": a.status} for a in alerts[:25]]},
    }
    pts = store.downsample(docs, series_points)
    hp = store.downsample(analyses, series_points) if analyses else []
    m["series"] = {
        "labels": [as_utc(d["timestamp"]).isoformat() for d in pts],
        "battery_pct": [d["battery_pct"] for d in pts], "temp_internal": [d["temp_internal"] for d in pts],
        "temp_battery": [d["temp_battery"] for d in pts], "power_w": [d["power_consumption_w"] for d in pts],
        "solar_w": [d["solar_power_w"] for d in pts], "signal_dbm": [d["signal_strength_dbm"] if d["comm_status"] in ("CONNECTED", "DEGRADED") else None for d in pts],
        "health_labels": [as_utc(a["timestamp"]).isoformat() for a in hp], "health": [a["health_score"] for a in hp],
    }
    return m


def to_jsonable(m):
    """Convert datetimes for JSON."""
    out = dict(m)
    out["start"], out["end"] = m["start"].isoformat(), m["end"].isoformat()
    out["commands"] = dict(m["commands"], list=[dict(c, time=c["time"].isoformat()) for c in m["commands"]["list"]])
    out["alerts"] = dict(m["alerts"], list=[dict(a, time=a["time"].isoformat()) for a in m["alerts"]["list"]])
    return out


def metrics_as_text(sat, title, m):
    """Compact fact sheet used as the ONLY source for AI / demo summaries."""
    if not m["samples"]:
        return f"{title}: no telemetry stored for {sat.satellite_id} in this window."
    return (
        f"{title} - satellite {sat.satellite_id} ({sat.name}); window {m['start']:%Y-%m-%d %H:%M} to {m['end']:%Y-%m-%d %H:%M} UTC "
        f"({m['hours']} h, {m['samples']} samples).\n"
        f"Power: average consumption {m['power']['avg_w']} W (max {m['power']['max_w']} W), average solar {m['power']['avg_solar_w']} W.\n"
        f"Battery: {m['battery']['start_pct']}% -> {m['battery']['end_pct']}% (min {m['battery']['min_pct']}%, avg {m['battery']['avg_pct']}%, min voltage {m['battery']['min_voltage']} V).\n"
        f"Thermal: internal average {m['thermal']['avg_internal']} C, range {m['thermal']['min_internal']} to {m['thermal']['max_internal']} C, battery max {m['thermal']['max_battery']} C.\n"
        f"Communication: in contact {m['comm']['contact_pct']}% of samples, average signal in contact {m['comm']['avg_signal_dbm']} dBm, SNR {m['comm']['avg_snr_db']} dB, degraded {m['comm']['degraded_pct']}% of contact.\n"
        f"Health: average {m['health']['avg']}, minimum {m['health']['min']}, final {m['health']['end']}.\n"
        f"ML anomalies: {m['anomalies']['count']} flagged samples ({m['anomalies']['pct']}%), by subsystem {m['anomalies']['by_subsystem']}.\n"
        f"Commands executed: {m['commands']['total']} ({m['commands']['success']} success, {m['commands']['rejected']} rejected).\n"
        f"Alerts raised: {m['alerts']['critical']} critical, {m['alerts']['warning']} warning."
    )
