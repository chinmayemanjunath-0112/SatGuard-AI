"""Read/write helpers for MongoDB telemetry (no business logic here)."""
from datetime import timedelta

from core import mongo
from core.mongo import as_utc, clean

# Parameter catalogue: key -> (label, unit, group). Drives UI selectors and CSV export.
PARAMETERS = {
    "battery_voltage": ("Battery voltage", "V", "Power"), "battery_pct": ("Battery level", "%", "Power"),
    "current_a": ("Bus current", "A", "Power"), "power_consumption_w": ("Power consumption", "W", "Power"),
    "solar_voltage": ("Solar panel voltage", "V", "Power"), "solar_current": ("Solar panel current", "A", "Power"),
    "solar_power_w": ("Solar panel power", "W", "Power"),
    "temp_internal": ("Internal temperature", "°C", "Thermal"), "temp_external": ("External temperature", "°C", "Thermal"),
    "temp_battery": ("Battery temperature", "°C", "Thermal"),
    "signal_strength_dbm": ("Signal strength", "dBm", "Communication"), "snr_db": ("Signal-to-noise ratio", "dB", "Communication"),
    "data_rate_kbps": ("Data transmission rate", "kbps", "Communication"),
    "altitude_km": ("Altitude", "km", "Orbital"), "velocity_kms": ("Orbital velocity", "km/s", "Orbital"),
    "latitude": ("Latitude", "°", "Orbital"), "longitude": ("Longitude", "°", "Orbital"),
    "orbit_phase_deg": ("Orbital position (phase)", "°", "Orbital"),
    "roll": ("Roll", "°", "Attitude"), "pitch": ("Pitch", "°", "Attitude"), "yaw": ("Yaw", "°", "Attitude"),
    "angular_velocity": ("Angular velocity", "°/s", "Attitude"),
}
RANGES = {"15m": 15, "1h": 60, "6h": 360, "24h": 1440, "all": None}
LIST_FIELDS = ["timestamp"] + list(PARAMETERS) + ["comm_status", "in_eclipse", "operating_mode", "payload_active", "power_saving"]


def insert_telemetry(docs):
    if docs:
        mongo.col(mongo.TELEMETRY).insert_many(docs)


def latest(satellite_id):
    return mongo.col(mongo.TELEMETRY).find_one({"satellite_id": satellite_id}, sort=[("timestamp", -1)])


def latest_n(satellite_id, n=30):
    cur = mongo.col(mongo.TELEMETRY).find({"satellite_id": satellite_id}).sort("timestamp", -1).limit(n)
    return list(cur)[::-1]


def parse_range(range_key, satellite_id=None, since=None, until=None):
    """Return (start, end) datetimes. Relative ranges end at the latest sample."""
    last = latest(satellite_id) if satellite_id else None
    end = as_utc(last["timestamp"]) if last else mongo.utcnow()
    if until:
        end = until
    if since:
        return since, end
    minutes = RANGES.get(range_key, 60)
    return (end - timedelta(minutes=minutes) if minutes else None), end


def query_range(satellite_id, start, end, fields=None, limit=20000):
    q = {"satellite_id": satellite_id}
    ts = {}
    if start:
        ts["$gte"] = start
    if end:
        ts["$lte"] = end
    if ts:
        q["timestamp"] = ts
    proj = None
    if fields:
        proj = {f: 1 for f in set(fields) | {"timestamp"}}
    docs = list(mongo.col(mongo.TELEMETRY).find(q, proj).sort("timestamp", 1).limit(limit))
    return docs


def downsample(docs, max_points=300):
    if len(docs) <= max_points:
        return docs
    step = len(docs) / max_points
    return [docs[int(i * step)] for i in range(max_points)] + [docs[-1]]


def series(docs, parameter):
    return [d.get(parameter) for d in docs]


def stats_for(docs, parameter):
    vals = [d[parameter] for d in docs if d.get(parameter) is not None]
    if not vals:
        return {"min": None, "max": None, "avg": None, "count": 0}
    return {"min": round(min(vals), 3), "max": round(max(vals), 3), "avg": round(sum(vals) / len(vals), 3), "count": len(vals)}


def to_json(doc):
    return clean(doc) if doc else None
