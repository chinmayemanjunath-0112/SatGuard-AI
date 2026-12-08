"""Build the digital-twin state from the *real* simulated state (Satellite + SubsystemConfig + latest telemetry).

Nothing here is drawn from a static template: change a command / fault / telemetry and
the twin changes on the next poll.
"""
from alerts.models import Alert
from ai_engine import analysis as ai_analysis
from satellites.models import Satellite
from telemetry import store


def _level(score):
    return "ok" if score >= 80 else "warn" if score >= 55 else "crit"


def build_state(sat: Satellite):
    doc = store.latest(sat.satellite_id) if sat.status != "OFFLINE" else None
    analysis = ai_analysis.latest_analysis(sat.satellite_id) if doc else None
    subs_cfg = {s.subsystem: s for s in sat.subsystems.all()}
    open_alerts = list(Alert.objects.filter(satellite=sat).exclude(status="RESOLVED").exclude(severity="INFO"))
    by_cat = {}
    for a in open_alerts:
        by_cat.setdefault(a.category, []).append(a)
    scores = (analysis or {}).get("subsystem_health", {})

    def sub(code, cat, score_key, readings):
        cfg = subs_cfg.get(code)
        status = cfg.status if cfg else "ONLINE"
        alerts = by_cat.get(cat, [])
        score = scores.get(score_key, 100.0)
        if status == "ONLINE" and alerts:
            status = "DEGRADED"
        level = {"OFFLINE": "off", "RESTARTING": "warn"}.get(status) or _level(score)
        if alerts and any(a.severity == "CRITICAL" for a in alerts):
            level = "crit"
        return {"code": code, "status": status, "level": level, "score": score, "readings": readings,
                "alerts": [a.title for a in alerts]}

    d = doc or {}
    safe = sat.operating_mode == "SAFE"
    payload_on = bool(d.get("payload_active")) if doc else sat.payload_active and not safe
    cpu = round(18 + (22 if payload_on else 0) + (6 if d.get("comm_status") in ("CONNECTED", "DEGRADED") else 0) - (8 if safe else 0), 0)
    obc_cfg = subs_cfg.get("OBC")
    subsystems = {
        "POWER": sub("POWER", "POWER", "POWER", [
            ("Battery", f"{d.get('battery_pct', 0):.0f} %"), ("Bus voltage", f"{d.get('battery_voltage', 0):.2f} V"),
            ("Consumption", f"{d.get('power_consumption_w', 0):.1f} W"), ("Solar array", f"{d.get('solar_power_w', 0):.1f} W"),
            ("Illumination", "Eclipse" if d.get("in_eclipse") else "Sunlit")]),
        "THERMAL": sub("THERMAL", "THERMAL", "THERMAL", [
            ("Internal", f"{d.get('temp_internal', 0):.1f} °C"), ("External", f"{d.get('temp_external', 0):.1f} °C"),
            ("Battery", f"{d.get('temp_battery', 0):.1f} °C")]),
        "COMM": sub("COMM", "COMM", "COMM", [
            ("Link", d.get("comm_status", "-")), ("Signal", f"{d.get('signal_strength_dbm', 0):.1f} dBm"),
            ("SNR", f"{d.get('snr_db', 0):.1f} dB"), ("Data rate", f"{d.get('data_rate_kbps', 0):.0f} kbps"),
            ("Station", d.get("ground_station") or "none")]),
        "ADCS": sub("ADCS", "ATTITUDE", "ATTITUDE", [
            ("Roll", f"{d.get('roll', 0):.2f}°"), ("Pitch", f"{d.get('pitch', 0):.2f}°"), ("Yaw", f"{d.get('yaw', 0):.2f}°"),
            ("Ang. velocity", f"{d.get('angular_velocity', 0):.3f} °/s"), ("Pointing", "Sun-pointing" if safe else "Nadir")]),
        "PAYLOAD": {"code": "PAYLOAD", "status": subs_cfg["PAYLOAD"].status if "PAYLOAD" in subs_cfg else "ONLINE",
                    "level": "off" if not payload_on else "ok", "score": 100.0 if payload_on else 0.0, "alerts": [],
                    "readings": [("State", "ACTIVE" if payload_on else "INACTIVE"), ("Power draw", f"{sat.payload_power_w:.1f} W" if payload_on else "0 W"),
                                 ("Safe mode hold", "Yes" if safe else "No")]},
        "OBC": {"code": "OBC", "status": obc_cfg.status if obc_cfg else "ONLINE", "level": "warn" if safe else "ok", "score": 100.0, "alerts": [],
                "readings": [("Mode", "SAFE" if safe else "NOMINAL"), ("CPU load", f"{cpu:.0f} %"), ("Reboots", str(sat.reboot_count)),
                             ("Last reboot", sat.last_reboot_at.strftime("%Y-%m-%d %H:%M UTC") if sat.last_reboot_at else "never")]},
    }
    return {
        "satellite": sat.satellite_id, "name": sat.name, "status": sat.status, "level": sat.level,
        "mode": sat.operating_mode, "power_saving": bool(d.get("power_saving", sat.power_saving)), "payload_active": payload_on,
        "scenario": sat.scenario, "health": round(sat.health_score, 1), "in_eclipse": bool(d.get("in_eclipse")),
        "comm_status": d.get("comm_status", "-"), "has_telemetry": bool(doc), "subsystems": subsystems,
        "anomaly": {"flag": bool(analysis and analysis["is_anomaly"]), "score": (analysis or {}).get("anomaly_score")},
        "open_alerts": len(open_alerts),
        "timestamp": doc["timestamp"].isoformat() if doc else None,
    }
