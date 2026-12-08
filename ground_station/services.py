"""Simulated ground-station geometry: look angles, visibility and pass prediction."""
from core import orbital as orb
from telemetry.models import SimulationState


def sat_ecef(sat, t_unix):
    pos = orb.position_eci(sat.altitude_km, sat.eccentricity, sat.inclination_deg, sat.raan_deg, sat.phase_deg, t_unix)
    return orb.eci_to_ecef(pos, t_unix), pos


def current_geometry(sat, station, t_unix):
    ecef, _ = sat_ecef(sat, t_unix)
    az, el, rng = orb.look_angles(ecef, station.latitude, station.longitude, station.altitude_m)
    expected = orb.expected_signal_dbm(rng, el)
    return {"azimuth": az, "elevation": el, "range_km": rng, "visible": el >= station.min_elevation_deg,
            "above_horizon": el > 0, "expected_signal_dbm": expected,
            "snr_db": max(-20.0, min(40.0, expected - orb.NOISE_FLOOR_DBM))}


def predict_passes(sat, station, t0_unix, horizon_s=86400, step_s=20, max_passes=6):
    """Scan forward in simulated time and return upcoming communication windows."""
    passes, cur = [], None
    t = t0_unix
    while t <= t0_unix + horizon_s and len(passes) < max_passes:
        ecef, _ = sat_ecef(sat, t)
        az, el, _ = orb.look_angles(ecef, station.latitude, station.longitude, station.altitude_m)
        if el >= station.min_elevation_deg:
            if cur is None:
                cur = {"aos": t, "aos_az": az, "max_el": el, "los": t, "los_az": az, "track": []}
            cur["max_el"] = max(cur["max_el"], el)
            cur["los"], cur["los_az"] = t, az
            cur["track"].append((round(az, 1), round(el, 1)))
        elif cur is not None:
            passes.append(cur)
            cur = None
        t += step_s
    if cur is not None and len(passes) < max_passes:
        passes.append(cur)
    for p in passes:
        p["duration_s"] = p["los"] - p["aos"]
    return passes


def sim_now_unix():
    return SimulationState.load().sim_clock.timestamp()
