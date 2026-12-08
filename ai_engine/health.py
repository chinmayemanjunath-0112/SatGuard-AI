"""Explainable health scoring from the latest telemetry sample.

Each subsystem gets a 0-100 score by comparing its parameters with the
satellite's configured thresholds (``band_score``). The overall score blends
the average and the worst subsystem, minus a penalty if the ML model flagged
the sample. Inputs are real telemetry values - nothing random.
"""


def band_score(x, ok, warn, crit):
    """100 inside the OK limit, 65 at the warning limit, 30 at critical, 0 beyond.

    Works for both 'higher is worse' (ok < warn < crit) and 'lower is worse'.
    """
    d = (x - ok) / (warn - ok) if warn != ok else 0.0
    if d <= 0:
        return 100.0
    if d <= 1:
        return 100.0 - 35.0 * d
    e = (x - warn) / (crit - warn) if crit != warn else 1.0
    if e <= 1:
        return 65.0 - 35.0 * e
    return max(0.0, 30.0 - 30.0 * (e - 1.0))


def subsystem_scores(doc, sat):
    attitude = max(abs(doc.get("roll", 0)), abs(doc.get("pitch", 0)), abs(doc.get("yaw", 0)))
    power = min(
        band_score(doc["battery_voltage"], sat.battery_voltage_warn + 0.8, sat.battery_voltage_warn, sat.battery_voltage_crit),
        band_score(doc["battery_pct"], 50, 25, 10),
        band_score(doc["power_consumption_w"], sat.power_warn_w * 0.8, sat.power_warn_w, sat.power_warn_w * 1.25),
    )
    if not doc.get("in_eclipse") and sat.solar_max_w:
        power = min(power, band_score(doc["solar_power_w"] / sat.solar_max_w, 0.7, 0.6, 0.4))
    thermal = min(
        band_score(doc["temp_internal"], sat.temp_warn - 15, sat.temp_warn, sat.temp_crit),
        band_score(doc["temp_battery"], sat.temp_warn - 20, sat.temp_warn - 5, sat.temp_crit - 5),
    )
    if doc.get("comm_status") == "LOST":
        comm = 5.0
    else:
        comm = band_score(doc.get("signal_residual_db", 0), -2.0, -sat.signal_residual_warn_db, -2 * sat.signal_residual_warn_db)
    att = band_score(attitude, 2.0, sat.attitude_warn_deg, 2 * sat.attitude_warn_deg)
    return {"POWER": round(power, 1), "THERMAL": round(thermal, 1), "COMM": round(comm, 1), "ATTITUDE": round(att, 1)}


def overall_health(scores, is_anomaly=False):
    vals = list(scores.values())
    health = 0.5 * (sum(vals) / len(vals)) + 0.5 * min(vals)
    if is_anomaly:
        health -= 8.0
    return round(max(0.0, min(100.0, health)), 1)
