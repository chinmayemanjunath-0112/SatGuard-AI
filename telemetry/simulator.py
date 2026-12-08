"""Physics-flavoured satellite telemetry simulator (pure Python, no Django).

Why this isn't ``random.uniform``: every value is derived from the same model,
so the parameters are *correlated* and *continuous*:

  orbit position -> sunlit / eclipse -> solar power -> battery state of charge
  load (mode, payload, comms) -> bus current -> battery voltage / temperature
  ground-station geometry -> link budget -> signal strength / SNR / data rate

State that must persist between samples (battery charge, thermal inertia) lives
on ``VirtualSat``; everything else is a deterministic function of time plus a
small seeded noise term (reproducible per satellite + timestamp).

Operating conditions are configurable via ``scenario`` (fault injection) that
ramp in over ``FAULT_RAMP_S`` simulated seconds - see docs/ARCHITECTURE.md.
"""
import math
import random
import zlib
from dataclasses import dataclass, field

from core import orbital as orb

FAULT_RAMP_S = 1800.0   # a fault grows from 0 to 100 % severity over 30 simulated minutes
BUS_NOMINAL_V = 8.0


@dataclass
class VirtualSat:
    satellite_id: str
    altitude_km: float = 550.0
    eccentricity: float = 0.001
    inclination_deg: float = 97.6
    raan_deg: float = 0.0
    phase_deg: float = 0.0
    battery_capacity_wh: float = 80.0
    solar_max_w: float = 60.0
    payload_power_w: float = 12.0
    operating_mode: str = "NOMINAL"
    power_saving: bool = False
    payload_active: bool = True
    scenario: str = "NOMINAL"
    fault_started_unix: float | None = None
    battery_soc: float = 92.0
    temp_internal: float = 20.0
    temp_external: float = 10.0
    temp_battery: float = 18.0
    restarting: frozenset = field(default_factory=frozenset)  # {"comm","payload","power"}


def fault_ramp(v, t_unix):
    if v.scenario == "NOMINAL" or v.fault_started_unix is None:
        return 0.0
    return max(0.0, min(1.0, (t_unix - v.fault_started_unix) / FAULT_RAMP_S))


def battery_cell_voltage(soc_frac):
    """Simple Li-ion open-circuit curve (per cell)."""
    s = max(0.0, min(1.0, soc_frac))
    return 3.2 + 0.95 * s ** 0.8


def _smooth(t, period, phase):
    return math.sin(2 * math.pi * t / period + phase), 2 * math.pi / period * math.cos(2 * math.pi * t / period + phase)


def step(v, t_unix, dt, stations, sim_clock_unix=None):
    """Advance ``v`` by ``dt`` simulated seconds ending at ``t_unix``.

    Returns a telemetry dict (without satellite_id/timestamp). Mutates v's state.
    ``stations``: objects with latitude, longitude, altitude_m, min_elevation_deg, code.
    """
    rng = random.Random(f"{v.satellite_id}:{int(t_unix)}")
    ramp = fault_ramp(v, t_unix)
    safe = v.operating_mode == "SAFE"
    payload_on = v.payload_active and not safe and "payload" not in v.restarting

    # ---- orbit ----
    pos = orb.position_eci(v.altitude_km, v.eccentricity, v.inclination_deg, v.raan_deg, v.phase_deg, t_unix)
    u = orb.argument_of_latitude(v.phase_deg, v.altitude_km, t_unix)
    lat, lon, alt = orb.subpoint(pos, t_unix)
    vel = orb.velocity_kms(v.altitude_km, v.eccentricity, u)
    sun = orb.sun_vector(t_unix)
    eclipse = orb.in_eclipse(pos, sun)
    sunf = orb.sun_factor(pos, sun)

    # ---- communications geometry / link budget ----
    ecef = orb.eci_to_ecef(pos, t_unix)
    best = orb.best_station(ecef, stations) if stations else None
    if best:
        st, az, el, rng_km = best
        expected = orb.expected_signal_dbm(rng_km, el)
        in_view = el >= st.min_elevation_deg
        station_code = st.code
    else:
        az = el = rng_km = 0.0
        expected, in_view, station_code = orb.NO_SIGNAL_DBM, False, ""
        el = -90.0
    comm_fault = ramp * 16.0 if v.scenario == "COMM_FAULT" else 0.0
    comm_restart = "comm" in v.restarting                   # commanded restart (expected, not a failure)
    comm_down = comm_restart or (v.scenario == "COMM_FAULT" and ramp >= 1.0)   # fully developed fault = link lost
    signal = expected - comm_fault + rng.gauss(0, 0.5 if expected > orb.NO_SIGNAL_DBM else 0.0)
    signal = max(orb.NO_SIGNAL_DBM, signal)
    residual = (signal - expected) if expected > orb.NO_SIGNAL_DBM else rng.gauss(0, 0.3)
    snr = max(-20.0, min(40.0, signal - orb.NOISE_FLOOR_DBM + rng.gauss(0, 0.3)))
    if comm_down:
        comm_status = "LOST"
    elif not in_view:
        comm_status = "LOS"
    elif residual < -6.0:
        comm_status = "DEGRADED"
    else:
        comm_status = "CONNECTED"
    contact = comm_status in ("CONNECTED", "DEGRADED")
    rate_scale = 0.5 if (safe or v.power_saving) else 1.0
    data_rate = 512.0 * rate_scale * max(0.1, min(1.0, (snr - 3) / 15)) if contact else 0.0

    # ---- electrical load ----
    load = 3.0                                              # onboard computer
    load += 3.0 if safe else 4.0                            # ADCS
    load += (1.5 + (3.0 if contact else 0.0)) if (safe or v.power_saving) else (2.0 + (6.0 if contact else 0.0))
    if comm_down:
        load -= 2.0
    if payload_on:
        load += v.payload_power_w
    heater = 3.0 if v.temp_battery < 5.0 else 0.0
    load += heater
    if v.power_saving and not safe:
        load *= 0.8
    if "power" in v.restarting:
        load *= 0.6                                         # non-essential loads shed during EPS reset
    if v.scenario == "LOAD_SPIKE":
        load += 20.0 * ramp
    load += rng.gauss(0, 0.15)
    load = max(1.0, load)

    # ---- solar array ----
    degrade = 1.0 - (0.7 * ramp if v.scenario == "POWER_FAULT" else 0.0)
    solar_p = v.solar_max_w * sunf * degrade * (1 + rng.gauss(0, 0.004)) if sunf > 0 else 0.0
    solar_v = (17.5 * (0.9 + 0.1 * sunf) * (1 - 0.1 * (1 - degrade))) if sunf > 0 else 0.15
    solar_i = solar_p / solar_v if sunf > 0 else 0.0

    # ---- battery (state of charge integration) ----
    soc_before = v.battery_soc
    net_w = solar_p - load
    if net_w > 0:
        taper = 1.0 if v.battery_soc < 90 else max(0.1, (100 - v.battery_soc) / 10.0)
        v.battery_soc += net_w * 0.92 * taper * dt / 3600.0 / v.battery_capacity_wh * 100.0
    else:
        v.battery_soc += net_w * dt / 3600.0 / v.battery_capacity_wh * 100.0
    v.battery_soc = max(0.0, min(100.0, v.battery_soc))
    batt_i = (load - solar_p) / max(5.0, BUS_NOMINAL_V)     # + discharging, - charging
    pack_v = 2 * battery_cell_voltage(v.battery_soc / 100.0) - 0.08 * batt_i + rng.gauss(0, 0.008)
    rate_pct_min = (v.battery_soc - soc_before) / max(dt, 1.0) * 60.0
    bus_i = load / max(5.0, pack_v)

    # ---- thermal (first order lag towards an equilibrium) ----
    sun_term = 5.4 if sunf > 0 else -7.2
    eq_int = 14.0 + 0.22 * load + sun_term + (45.0 * ramp if v.scenario == "THERMAL_FAULT" else 0.0)
    eq_ext = (58.0 * sunf if sunf > 0 else -62.0)
    eq_bat = v.temp_internal - 2.0 + 0.8 * abs(batt_i) + (heater * 0.8)
    k = lambda tau: 1 - math.exp(-dt / tau)  # noqa: E731
    v.temp_internal += (eq_int - v.temp_internal) * k(2400.0)
    v.temp_external += (eq_ext - v.temp_external) * k(900.0)
    v.temp_battery += (eq_bat - v.temp_battery) * k(1800.0)

    # ---- attitude (nadir pointing with small oscillations) ----
    amp = 2.5 if safe else 1.0
    t = t_unix - orb.EPOCH_UNIX
    ph = [(zlib.crc32((v.satellite_id + s).encode()) % 628) / 100.0 for s in "rpy"]
    angles, rates = [], []
    for i, (p1, p2) in enumerate([(5400.0, 610.0), (4700.0, 530.0), (6100.0, 700.0)]):
        s1, d1 = _smooth(t, p1, ph[i])
        s2, d2 = _smooth(t, p2, ph[i] + 1.3)
        angles.append(amp * (0.35 * s1 + 0.10 * s2))
        rates.append(amp * (0.35 * d1 + 0.10 * d2))
    drift = ramp if v.scenario == "ATTITUDE_FAULT" else 0.0
    biases = (11.0 * drift, 7.0 * drift, 5.0 * drift)
    roll, pitch, yaw = (angles[i] + biases[i] + rng.gauss(0, 0.02) for i in range(3))
    orbit_rate_deg_s = math.degrees(orb.mean_motion(v.altitude_km))
    spin = 0.25 * drift
    wx, wy, wz = rates[0] + spin, rates[1] + orbit_rate_deg_s + spin, rates[2] + 0.5 * spin
    ang_vel = math.sqrt(wx * wx + wy * wy + wz * wz)

    return {
        "sim_time_unix": t_unix,
        # power
        "battery_voltage": round(pack_v, 3), "battery_pct": round(v.battery_soc, 2),
        "battery_rate_pct_min": round(rate_pct_min, 4), "current_a": round(bus_i, 3),
        "battery_current_a": round(batt_i, 3), "power_consumption_w": round(load, 2),
        "solar_voltage": round(solar_v, 2), "solar_current": round(solar_i, 3), "solar_power_w": round(solar_p, 2),
        # thermal
        "temp_internal": round(v.temp_internal, 2), "temp_external": round(v.temp_external, 2),
        "temp_battery": round(v.temp_battery, 2),
        # communication
        "signal_strength_dbm": round(signal, 2), "signal_residual_db": round(residual, 2), "snr_db": round(snr, 2),
        "comm_status": comm_status, "comm_restart": comm_restart, "data_rate_kbps": round(data_rate, 1), "ground_station": station_code if contact else "",
        "station_elevation_deg": round(el, 2), "station_azimuth_deg": round(az, 2),
        # orbital
        "altitude_km": round(alt, 3), "velocity_kms": round(vel, 4), "latitude": round(lat, 4), "longitude": round(lon, 4),
        "orbit_phase_deg": round(math.degrees(u) % 360, 3), "in_eclipse": bool(eclipse),
        "pos_x_km": round(pos[0], 2), "pos_y_km": round(pos[1], 2), "pos_z_km": round(pos[2], 2),
        # attitude
        "roll": round(roll, 3), "pitch": round(pitch, 3), "yaw": round(yaw, 3), "angular_velocity": round(ang_vel, 4),
        # state
        "operating_mode": v.operating_mode, "power_saving": bool(v.power_saving), "payload_active": bool(payload_on),
        "scenario": v.scenario, "fault_severity": round(ramp, 3),
    }
