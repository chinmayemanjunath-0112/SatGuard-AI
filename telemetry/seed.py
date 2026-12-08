"""Demo data: ground stations, satellites, 24 h of simulated history, missions, commands.

History is produced by the SAME simulator and passes through the SAME ML detector and
alert engine as live data, so dashboards, alerts and reports start populated with
internally consistent records (not hand-typed numbers).

Fault timeline (hours before 'now'):
  ECE-SAT-02  comm degradation 18 h -> 16.8 h ago, fixed by RESTART_COMM
  ECE-SAT-04  attitude drift   10 h -> 9 h ago,     fixed by REBOOT
  ECE-SAT-01  solar degradation 5 h -> 4 h ago,     fixed by RESTART_POWER
  ECE-SAT-03  thermal failure started 55 min ago and is STILL ACTIVE (live demo of alerts + ML)
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone

from ai_engine import analysis as ai_analysis
from ai_engine import ml
from alerts import engine as alert_engine
from alerts.models import Alert
from commands.models import Command
from core import mongo
from core import orbital as orb
from ground_station.models import GroundStation
from missions.models import Mission, MissionAssignment
from satellites.models import Satellite, SubsystemConfig

from . import simulator, store
from .models import SimulationState

STATIONS = [
    dict(code="BLR-GS", name="Bengaluru Demo Ground Station", latitude=13.03, longitude=77.51, altitude_m=900, is_primary=True, antenna_diameter_m=3.7),
    dict(code="SVB-GS", name="Svalbard Demo Ground Station", latitude=78.23, longitude=15.39, altitude_m=450, antenna_diameter_m=11.0),
    dict(code="HNL-GS", name="Hawaii Demo Ground Station", latitude=20.72, longitude=-156.26, altitude_m=10, antenna_diameter_m=5.0),
    dict(code="PER-GS", name="Perth Demo Ground Station", latitude=-31.80, longitude=115.89, altitude_m=20, antenna_diameter_m=4.5),
]
SATELLITES = [
    dict(satellite_id="ECE-SAT-01", name="Aryan Pathfinder", altitude_km=550, inclination_deg=97.6, raan_deg=40, phase_deg=10, eccentricity=0.0012,
         description="Sun-synchronous technology demonstrator (simulated)."),
    dict(satellite_id="ECE-SAT-02", name="Vega Sense", altitude_km=600, inclination_deg=55.0, raan_deg=120, phase_deg=95, eccentricity=0.0008,
         description="Mid-inclination remote-sensing satellite (simulated)."),
    dict(satellite_id="ECE-SAT-03", name="Kalpa Thermal", altitude_km=520, inclination_deg=51.6, raan_deg=200, phase_deg=180, eccentricity=0.0015,
         description="Thermal-control experiment platform (simulated)."),
    dict(satellite_id="ECE-SAT-04", name="Garuda Relay", altitude_km=700, inclination_deg=98.2, raan_deg=280, phase_deg=250, eccentricity=0.0006,
         description="Communication relay demonstrator (simulated)."),
    dict(satellite_id="ECE-SAT-05", name="Pragya Imager", altitude_km=480, inclination_deg=40.0, raan_deg=330, phase_deg=300, eccentricity=0.0010,
         status="STANDBY", power_saving=True, payload_active=False, description="Imaging satellite held in standby (simulated)."),
    dict(satellite_id="ECE-SAT-06", name="Sarang Legacy", altitude_km=650, inclination_deg=82.0, raan_deg=15, phase_deg=45, eccentricity=0.0010,
         status="OFFLINE", payload_active=False, description="Decommissioned satellite, no telemetry (simulated)."),
]
# (satellite_id, scenario, start_h_ago, end_h_ago or None=ongoing, fixing command)
FAULTS = [
    ("ECE-SAT-02", "COMM_FAULT", 18.0, 16.8, "RESTART_COMM"),
    ("ECE-SAT-04", "ATTITUDE_FAULT", 10.0, 9.0, "REBOOT"),
    ("ECE-SAT-01", "POWER_FAULT", 5.0, 4.0, "RESTART_POWER"),
    ("ECE-SAT-03", "THERMAL_FAULT", 55 / 60, None, None),
]
INTERVAL = 60.0


def flush():
    Mission.objects.all().delete()
    Alert.objects.all().delete()
    Command.objects.all().delete()
    Satellite.objects.all().delete()
    GroundStation.objects.all().delete()
    SimulationState.objects.all().delete()
    db = mongo.get_db()
    for name in (mongo.TELEMETRY, mongo.ANOMALY, mongo.CONVERSATIONS, mongo.EVENTS, mongo.COMM_LOGS):
        db[name].delete_many({})


def create_base():
    for s in STATIONS:
        GroundStation.objects.update_or_create(code=s["code"], defaults=s)
    for s in SATELLITES:
        sid = s["satellite_id"]
        Satellite.objects.update_or_create(satellite_id=sid, defaults={k: v for k, v in s.items() if k != "satellite_id"})


def simulate_history(hours=24.0, log=print):
    now = timezone.now().replace(microsecond=0)
    start = now - timedelta(hours=hours)
    steps = int(hours * 3600 / INTERVAL)
    stations = list(GroundStation.objects.filter(active=True))
    ml.load_bundle()                      # make sure a trained model exists (trains if missing)
    ops = get_user_model().objects.filter(profile__role__in=["OPERATOR", "ADMIN"]).order_by("username").first()
    fixes = []                            # (time, sat, command, result)
    for sat in Satellite.objects.exclude(status="OFFLINE"):
        v = sat.to_virtual()
        sat.anomaly_streak = 0
        faults = [f for f in FAULTS if f[0] == sat.satellite_id]
        docs, comm_events, prev_station = [], [], ""
        for i in range(steps):
            ts = start + timedelta(seconds=i * INTERVAL)
            h_ago = (now - ts).total_seconds() / 3600
            for _, scen, h0, h1, cmd in faults:
                if abs(h_ago - h0) < INTERVAL / 7200 and v.scenario == "NOMINAL":
                    v.scenario, v.fault_started_unix = scen, ts.timestamp()
                if h1 is not None and abs(h_ago - h1) < INTERVAL / 7200 and v.scenario == scen:
                    v.scenario, v.fault_started_unix = "NOMINAL", None
                    fixes.append((ts, sat, cmd))
            d = simulator.step(v, ts.timestamp(), INTERVAL, stations)
            d.update({"satellite_id": sat.satellite_id, "timestamp": ts, "source": "simulation"})
            docs.append(d)
            if d["ground_station"] != prev_station:
                comm_events.append({"timestamp": ts, "satellite_id": sat.satellite_id, "station_code": d["ground_station"] or prev_station,
                                    "event": "AOS" if d["ground_station"] else "LOS", "elevation_deg": d["station_elevation_deg"],
                                    "signal_dbm": d["signal_strength_dbm"], "message": "Simulated contact event"})
                prev_station = d["ground_station"]
        store.insert_telemetry(docs)
        analyses = ai_analysis.analyze_docs(sat, docs)
        ai_analysis.store_analysis(analyses)
        if comm_events:
            mongo.col(mongo.COMM_LOGS).insert_many(comm_events)
        with transaction.atomic():                       # alerts reconcile sample by sample, exactly like live mode
            for d, a in zip(docs, analyses):
                alert_engine.process_sample(sat, d, a)
        sat.apply_virtual(v)
        sat.scenario, sat.fault_started_unix = v.scenario, v.fault_started_unix
        sat.health_score = analyses[-1]["health_score"]
        sat.last_telemetry_at = docs[-1]["timestamp"]
        sat.contact_station = docs[-1]["ground_station"]
        sat.save()
        log(f"  {sat.satellite_id}: {len(docs)} samples, {sum(a['is_anomaly'] for a in analyses)} ML-flagged, health {sat.health_score:.0f}")
    state = SimulationState.load()
    state.sim_clock, state.last_real_tick = now, None
    state.save()
    # operator commands that fixed the historical faults + a few routine ones
    for ts, sat, cmd in fixes:
        c = Command.objects.create(satellite=sat, command_type=cmd, issued_by=ops, status="SUCCESS",
                                   result_message="Subsystem restarted; active fault cleared.", executed_at=ts)
        Command.objects.filter(pk=c.pk).update(issued_at=ts)
        mongo.col(mongo.EVENTS).insert_one({"timestamp": ts, "event_type": "COMMAND", "satellite_id": sat.satellite_id,
                                            "message": f"{cmd} executed (seed)", "command": cmd, "status": "SUCCESS"})
    routine = [("ECE-SAT-01", "REQUEST_TELEMETRY", 12.0), ("ECE-SAT-05", "ENABLE_POWER_SAVING", 20.0), ("ECE-SAT-02", "ACTIVATE_PAYLOAD", 8.0),
               ("ECE-SAT-04", "REQUEST_TELEMETRY", 3.0)]
    for sid, cmd, h in routine:
        ts = now - timedelta(hours=h)
        c = Command.objects.create(satellite=Satellite.objects.get(satellite_id=sid), command_type=cmd, issued_by=ops, status="SUCCESS",
                                   result_message="Executed (seeded history).", executed_at=ts)
        Command.objects.filter(pk=c.pk).update(issued_at=ts)
    return now


def create_missions(now):
    admin = get_user_model().objects.filter(profile__role="ADMIN").first()
    sat = lambda n: Satellite.objects.get(satellite_id=f"ECE-SAT-0{n}")  # noqa: E731
    rows = [
        ("MSN-001", "Thermal characterisation", "Measure thermal behaviour across several eclipse cycles.", 1, "COMPLETED", now - timedelta(hours=22), now - timedelta(hours=14)),
        ("MSN-002", "Earth-observation campaign", "Run the payload continuously and track power budget margin.", 2, "ACTIVE", now - timedelta(hours=10), None),
        ("MSN-003", "Link-margin survey", "Characterise downlink margin on all ground stations.", 4, "COMPLETED", now - timedelta(hours=16), now - timedelta(hours=8)),
        ("MSN-004", "Thermal anomaly investigation", "Investigate the thermal controller fault on Kalpa Thermal.", 3, "ACTIVE", now - timedelta(hours=1), None),
        ("MSN-005", "Attitude calibration", "Calibrate the attitude controller before imaging operations.", 5, "PLANNED", now + timedelta(hours=12), None),
    ]
    users = list(get_user_model().objects.filter(username__in=["operator", "analyst"]))
    for code, name, obj, n, status, s, e in rows:
        m, _ = Mission.objects.update_or_create(code=code, defaults=dict(name=name, objective=obj, satellite=sat(n), status=status,
                                                                          start_time=s, end_time=e, created_by=admin))
        for u in users:
            MissionAssignment.objects.get_or_create(mission=m, user=u, defaults={"duty": "Mission operator" if u.username == "operator" else "Telemetry analyst"})


def seed(hours=24.0, do_flush=False, retrain=False, log=print):
    if do_flush:
        log("Flushing existing data...")
        flush()
    mongo.get_db()                                           # fail early with a clear message if MongoDB is down
    create_base()
    if retrain:
        log("Training anomaly model...")
        ml.train()
    log(f"Simulating {hours:g} h of telemetry history (this takes a little while)...")
    now = simulate_history(hours, log)
    create_missions(now)
    log("Seed complete.")
