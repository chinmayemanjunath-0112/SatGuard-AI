"""Glue between telemetry, the ML model, health scoring and storage."""
from core import mongo
from core.mongo import as_utc
from . import health, ml


def analyze_docs(sat, docs, results=None):
    """Score telemetry docs for one satellite -> analysis documents (not yet stored).

    ``results`` lets callers pass pre-computed ``ml.score_docs`` output (batching).
    """
    results = results if results is not None else ml.score_docs(docs)
    out = []
    for d, r in zip(docs, results):
        subs = health.subsystem_scores(d, sat)
        out.append({
            "satellite_id": d["satellite_id"], "timestamp": d["timestamp"], "sim_time_unix": d.get("sim_time_unix"),
            "anomaly_score": r["anomaly_score"], "threshold": r["threshold"], "is_anomaly": r["is_anomaly"],
            "subsystem": r["subsystem"], "top_parameters": r["top_parameters"],
            "subsystem_detector_scores": r["subsystem_scores"], "subsystem_health": subs,
            "health_score": health.overall_health(subs, r["is_anomaly"]),
            "model_version": r["model_version"], "scenario": d.get("scenario"),
        })
    return out


def store_analysis(analyses):
    if analyses:
        mongo.col(mongo.ANOMALY).insert_many(analyses)


def latest_analysis(satellite_id):
    return mongo.col(mongo.ANOMALY).find_one({"satellite_id": satellite_id}, sort=[("timestamp", -1)])


def anomaly_history(satellite_id=None, limit=50, start=None):
    q = {"is_anomaly": True}
    if satellite_id:
        q["satellite_id"] = satellite_id
    if start:
        q["timestamp"] = {"$gte": start}
    return list(mongo.col(mongo.ANOMALY).find(q).sort("timestamp", -1).limit(limit))


def anomaly_counts_by_subsystem(satellite_id=None, start=None, end=None):
    q = {"is_anomaly": True}
    if satellite_id:
        q["satellite_id"] = satellite_id
    ts = {}
    if start:
        ts["$gte"] = start
    if end:
        ts["$lte"] = end
    if ts:
        q["timestamp"] = ts
    counts = {"POWER": 0, "THERMAL": 0, "COMM": 0, "ATTITUDE": 0}
    for d in mongo.col(mongo.ANOMALY).find(q, {"subsystem": 1}):
        if d.get("subsystem") in counts:
            counts[d["subsystem"]] += 1
    return counts


def recent_scores(satellite_id, limit=120):
    cur = mongo.col(mongo.ANOMALY).find({"satellite_id": satellite_id}, {"timestamp": 1, "anomaly_score": 1, "is_anomaly": 1, "health_score": 1}).sort("timestamp", -1).limit(limit)
    return list(cur)[::-1]


# ---- natural-language health summary (rule based, derived from real data) ----
RECOMMENDATIONS = {
    "POWER": ["Check solar array output against the sun angle and eclipse state.",
              "Review bus current / power consumption by mode; disable non-essential payload loads.",
              "Consider enabling power-saving mode, then 'Restart power subsystem' if the reading stays abnormal."],
    "THERMAL": ["Compare internal and battery temperature trends; look for load or heater anomalies.",
                "Reduce dissipation: deactivate payload or enter safe mode.",
                "Restart the power subsystem (heater controller) and watch the temperature trend for 2-3 samples."],
    "COMM": ["Confirm the ground station elevation: low elevation reduces link margin legitimately.",
             "Compare signal strength with the link-budget prediction (signal residual).",
             "Restart the communication subsystem; if the residual stays below normal, schedule a pass on another station."],
    "ATTITUDE": ["Inspect roll/pitch/yaw and angular velocity for a drift or spin trend.",
                 "Enter safe mode to stabilise sun-pointing and limit power loss.",
                 "Simulate a reboot to reset the attitude controller, then re-check attitude error."],
}


def health_summary(sat, doc, analysis, open_alerts):
    """Plain-English summary of the current satellite condition."""
    if doc is None:
        return {"headline": "No telemetry yet", "text": f"{sat.satellite_id} has no telemetry samples. Start the simulation.", "steps": []}
    score = analysis["health_score"] if analysis else sat.health_score
    subs = analysis["subsystem_health"] if analysis else {}
    verdict = "healthy" if score >= 80 else "degraded" if score >= 60 else "in poor health" if score >= 40 else "in critical condition"
    parts = [f"{sat.satellite_id} ({sat.name}) is {verdict} with a health score of {score:.0f}/100, operating in "
             f"{doc['operating_mode'].lower().replace('_', ' ')} mode" + (" with power saving on" if doc.get("power_saving") else "") + "."]
    parts.append(f"Battery is at {doc['battery_pct']:.0f}% ({doc['battery_voltage']:.2f} V), drawing {doc['power_consumption_w']:.1f} W "
                 f"while the array produces {doc['solar_power_w']:.1f} W ({'eclipse' if doc['in_eclipse'] else 'sunlit'}). "
                 f"Internal temperature is {doc['temp_internal']:.1f} °C.")
    parts.append(f"Link status: {doc['comm_status'].replace('LOS', 'out of station view')}"
                 + (f" via {doc['ground_station']}" if doc.get("ground_station") else "") + f", signal {doc['signal_strength_dbm']:.1f} dBm.")
    steps = []
    if analysis and analysis["is_anomaly"]:
        top = analysis["top_parameters"][0] if analysis["top_parameters"] else None
        sub = analysis.get("subsystem") or (top["subsystem"] if top else None)
        if top:
            parts.append(f"The ML model flags this sample as anomalous (score {analysis['anomaly_score']:.2f} vs threshold {analysis['threshold']:.2f}); "
                         f"the largest deviation is {top['parameter'].replace('_', ' ')} = {top['value']} ({top['z']:+.1f} σ from normal), pointing at the {sub} subsystem.")
        steps = RECOMMENDATIONS.get(sub, [])
    else:
        weak = [k for k, v in subs.items() if v < 80]
        if weak:
            parts.append("Subsystems needing attention: " + ", ".join(weak) + ".")
            steps = RECOMMENDATIONS.get(weak[0], [])
        else:
            parts.append("No anomaly detected in the latest sample.")
    if open_alerts:
        parts.append(f"{len(open_alerts)} open alert(s): " + "; ".join(a.title for a in open_alerts[:3]) + ".")
    headline = {"healthy": "Healthy"}.get(verdict, verdict.capitalize())
    return {"headline": headline, "score": round(score, 1), "text": " ".join(parts), "steps": steps, "subsystems": subs}
