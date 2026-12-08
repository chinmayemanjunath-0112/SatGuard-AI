"""MongoDB access layer (PyMongo).

Responsibilities split (see docs/DATABASE_SCHEMA.md):
  * SQLite  -> users, satellites, missions, commands, alerts, ground stations
  * MongoDB -> telemetry_data, anomaly_analysis, ai_conversations,
               simulation_events, communication_logs

``get_db()`` raises ``MongoUnavailable`` with a human readable message when the
server cannot be reached; ``core.middleware`` turns that into a helpful page /
JSON 503 so the app never shows a raw stack trace.
"""
import logging
import threading
import time
from datetime import datetime, timezone

from django.conf import settings

log = logging.getLogger("satguard.mongo")

TELEMETRY = "telemetry_data"
ANOMALY = "anomaly_analysis"
CONVERSATIONS = "ai_conversations"
EVENTS = "simulation_events"
COMM_LOGS = "communication_logs"

_FAILURE_BACKOFF_S = 5.0
_lock = threading.RLock()
_client = None
_db = None
_last_failure = 0.0
_last_error = ""


class MongoUnavailable(Exception):
    """MongoDB cannot be reached. ``detail`` explains why."""

    def __init__(self, detail=""):
        self.detail = detail
        super().__init__(detail or "MongoDB is unavailable")


def ensure_indexes(db):
    """Indexes for the frequently used query shapes (idempotent)."""
    db[TELEMETRY].create_index([("satellite_id", 1), ("timestamp", -1)])
    db[TELEMETRY].create_index([("timestamp", -1)])
    db[TELEMETRY].create_index([("satellite_id", 1), ("comm_status", 1), ("timestamp", -1)])
    db[TELEMETRY].create_index([("satellite_id", 1), ("operating_mode", 1), ("timestamp", -1)])
    db[ANOMALY].create_index([("satellite_id", 1), ("timestamp", -1)])
    db[ANOMALY].create_index([("is_anomaly", 1), ("timestamp", -1)])
    db[ANOMALY].create_index([("satellite_id", 1), ("is_anomaly", 1), ("timestamp", -1)])
    db[CONVERSATIONS].create_index([("user_id", 1), ("timestamp", 1)])
    db[EVENTS].create_index([("satellite_id", 1), ("timestamp", -1)])
    db[EVENTS].create_index([("event_type", 1), ("timestamp", -1)])
    db[COMM_LOGS].create_index([("satellite_id", 1), ("timestamp", -1)])
    db[COMM_LOGS].create_index([("station_code", 1), ("timestamp", -1)])


def _connect():
    if settings.MONGO_USE_MOCK:
        import mongomock

        client = mongomock.MongoClient(tz_aware=True)
    else:
        from pymongo import MongoClient

        client = MongoClient(
            settings.MONGODB_URI,
            serverSelectionTimeoutMS=settings.MONGODB_TIMEOUT_MS,
            tz_aware=True,
        )
        client.admin.command("ping")  # force a real connection attempt now
    db = client[settings.MONGODB_DB_NAME]
    ensure_indexes(db)
    return client, db


def get_db():
    """Return the cached database handle or raise ``MongoUnavailable``."""
    global _client, _db, _last_failure, _last_error
    with _lock:
        if _db is not None:
            return _db
        if time.monotonic() - _last_failure < _FAILURE_BACKOFF_S and _last_error:
            raise MongoUnavailable(_last_error)
        try:
            _client, _db = _connect()
            log.info("Connected to MongoDB (%s)", "mock" if settings.MONGO_USE_MOCK else settings.MONGODB_URI)
            return _db
        except Exception as exc:  # noqa: BLE001 - any connection problem
            _last_failure = time.monotonic()
            _last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
            raise MongoUnavailable(_last_error) from exc


def col(name):
    return get_db()[name]


def reset_connection():
    """Drop the cached client (tests; or after a mid-run connection error)."""
    global _client, _db, _last_failure, _last_error
    with _lock:
        _client = _db = None
        _last_failure = 0.0
        _last_error = ""


def mongo_status():
    """Non-raising status used by the UI status pill."""
    mode = "mock" if settings.MONGO_USE_MOCK else "mongodb"
    try:
        get_db()
        return {"ok": True, "mode": mode, "message": "In-memory mock (not persisted)" if mode == "mock" else "Connected"}
    except MongoUnavailable as exc:
        return {"ok": False, "mode": mode, "message": exc.detail}


def utcnow():
    return datetime.now(timezone.utc)


def as_utc(dt):
    """Normalise datetimes read back from Mongo (may be naive) to aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def clean(doc):
    """Make a Mongo document JSON-serialisable (ObjectId -> str, datetime -> ISO)."""
    if doc is None:
        return None
    out = {}
    for k, v in doc.items():
        if k == "_id":
            out["id"] = str(v)
        elif isinstance(v, datetime):
            out[k] = as_utc(v).isoformat()
        elif isinstance(v, dict):
            out[k] = clean(v)
        elif isinstance(v, list):
            out[k] = [clean(x) if isinstance(x, dict) else (as_utc(x).isoformat() if isinstance(x, datetime) else x) for x in v]
        else:
            out[k] = v
    return out
