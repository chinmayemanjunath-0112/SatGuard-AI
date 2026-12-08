"""Simulation engine: advances the simulated fleet one tick and stores results.

One *tick* (called by the browser every few seconds, or by
``manage.py simulation run``) does, in order:

1. advance the simulation clock by (real elapsed time x speed)
2. step every non-offline satellite's physics model and build one telemetry doc
3. write telemetry to MongoDB
4. run the ML anomaly detector on the new samples, store analysis
5. update health score, generate / de-duplicate / resolve alerts
6. log ground-station contact events (AOS / LOS) to communication_logs

A process-wide lock plus a minimum tick interval means several open browser
tabs cannot double-advance the simulation.
"""
import logging
import math
import threading
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from alerts import engine as alert_engine
from ai_engine import analysis as ai_analysis
from ai_engine import ml
from core import mongo
from ground_station.models import GroundStation
from satellites.models import Satellite, SubsystemConfig

from . import simulator, store
from .models import SimulationState

log = logging.getLogger("satguard.engine")
_lock = threading.Lock()
SUBSTEP_S = 60.0


def _restarting_set(sat, now):
    """Subsystems currently in a RESTARTING window; also completes finished restarts."""
    restarting = set()
    for sub in sat.subsystems.filter(status="RESTARTING"):
        if sub.restart_until and sub.restart_until > now:
            restarting.add(sub.subsystem.lower())
        else:
            sub.status, sub.restart_until = "ONLINE", None
            sub.save(update_fields=["status", "restart_until"])
    return restarting


def log_event(event_type, satellite_id, message, **extra):
    doc = {"timestamp": mongo.utcnow(), "event_type": event_type, "satellite_id": satellite_id, "message": message}
    doc.update(extra)
    mongo.col(mongo.EVENTS).insert_one(doc)


def advance(sat, v, sim_dt, now, clock_unix, stations):
    """Step one satellite by ``sim_dt`` simulated seconds; return the last telemetry doc."""
    n = max(1, math.ceil(sim_dt / SUBSTEP_S))
    dt = sim_dt / n
    doc = None
    t = clock_unix - sim_dt
    for _ in range(n):
        t += dt
        doc = simulator.step(v, t, dt, stations)
    doc.update({"satellite_id": sat.satellite_id, "timestamp": now, "source": "simulation"})
    return doc


def tick(now=None, force=False):
    """Advance the simulation. Returns a summary dict for the UI."""
    now = now or timezone.now()
    with _lock:
        state = SimulationState.load()
        summary = {"running": state.is_running, "speed": state.speed, "sim_clock": state.sim_clock.isoformat(), "advanced": False, "samples": 0}
        if not state.is_running:
            return summary
        if state.last_real_tick is None:
            real_dt = 1.0
        else:
            real_dt = (now - state.last_real_tick).total_seconds()
            if real_dt < settings.SIM_MIN_TICK_INTERVAL_S and not force:
                return summary
        real_dt = max(0.0, min(real_dt, settings.SIM_MAX_REAL_DT_S))
        sim_dt = real_dt * state.speed
        if sim_dt <= 0:
            return summary
        new_clock = state.sim_clock + timedelta(seconds=sim_dt)
        clock_unix = new_clock.timestamp()
        stations = list(GroundStation.objects.filter(active=True))
        telemetry_docs, per_sat = [], []
        for sat in Satellite.objects.exclude(status="OFFLINE"):
            v = sat.to_virtual(_restarting_set(sat, now))
            doc = advance(sat, v, sim_dt, now, clock_unix, stations)
            sat.apply_virtual(v)
            per_sat.append((sat, doc))
            telemetry_docs.append(doc)
        process_samples(per_sat, now)
        state.sim_clock, state.last_real_tick = new_clock, now
        state.save(update_fields=["sim_clock", "last_real_tick", "updated_at"])
        summary.update(advanced=True, samples=len(telemetry_docs), sim_clock=new_clock.isoformat())
        return summary


def process_samples(per_sat, now):
    """Store telemetry, run AI analysis + alerts, log contact events, persist satellite state."""
    docs = [d for _, d in per_sat]
    store.insert_telemetry(docs)
    ml_results = ml.score_docs(docs)            # one batched scoring call for the whole fleet
    for (sat, doc), res in zip(per_sat, ml_results):
        analysis = ai_analysis.analyze_docs(sat, [doc], [res])[0]
        ai_analysis.store_analysis([analysis])
        alert_engine.process_sample(sat, doc, analysis)
        sat.health_score = analysis["health_score"]
        sat.last_telemetry_at = doc["timestamp"]
        station = doc.get("ground_station") or ""
        if station != sat.contact_station:
            ev = "AOS" if station else "LOS"
            mongo.col(mongo.COMM_LOGS).insert_one({
                "timestamp": doc["timestamp"], "satellite_id": sat.satellite_id,
                "station_code": station or sat.contact_station, "event": ev,
                "elevation_deg": doc["station_elevation_deg"], "signal_dbm": doc["signal_strength_dbm"],
                "message": f"{'Acquisition of signal' if station else 'Loss of signal'} (simulated)"})
            sat.contact_station = station
        with transaction.atomic():
            sat.save()
