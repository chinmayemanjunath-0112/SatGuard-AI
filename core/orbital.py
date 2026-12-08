"""Simplified orbital mechanics shared by the simulator, orbit view and ground station.

IMPORTANT: this is a *simulation*. Orbits are idealised near-circular Kepler
orbits (tiny eccentricity, no drag / J2 / perturbations). Nothing here is real
satellite tracking data. The same formulas are mirrored in static/js/orbit.js.

Conventions: kilometres, seconds, radians internally; degrees at the API edge.
ECI frame: x toward vernal equinox, z toward north pole.
"""
import math
from datetime import datetime, timezone

MU = 398600.4418            # km^3/s^2, Earth gravitational parameter
RE = 6378.137               # km, Earth equatorial radius (spherical Earth used)
EPOCH_UNIX = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()  # phase reference epoch
J2000_UNIX = 946728000.0    # 2000-01-01T12:00:00Z
OBLIQUITY = math.radians(23.439)

# Link budget constants (S-band downlink, simplified)
FREQ_GHZ = 2.2
EIRP_DBM = 33.0             # ~2 W into 0 dBi antenna
GS_GAIN_DBI = 30.0
LOSSES_DB = 2.0
NOISE_FLOOR_DBM = -112.0    # ~1 MHz bandwidth, 2 dB noise figure
NO_SIGNAL_DBM = -140.0


def to_unix(dt):
    return dt.timestamp()


def semi_major(alt_km):
    return RE + alt_km


def mean_motion(alt_km):
    """rad/s"""
    return math.sqrt(MU / semi_major(alt_km) ** 3)


def orbit_period_s(alt_km):
    return 2 * math.pi / mean_motion(alt_km)


def argument_of_latitude(phase_deg, alt_km, t_unix):
    return math.radians(phase_deg) + mean_motion(alt_km) * (t_unix - EPOCH_UNIX)


def radius_km(alt_km, ecc, u):
    # perigee at u = 0; simplified (u used as the orbit angle)
    return semi_major(alt_km) * (1 - ecc * math.cos(u))


def velocity_kms(alt_km, ecc, u):
    """Vis-viva equation."""
    a = semi_major(alt_km)
    r = radius_km(alt_km, ecc, u)
    return math.sqrt(MU * (2 / r - 1 / a))


def position_eci(alt_km, ecc, inc_deg, raan_deg, phase_deg, t_unix):
    u = argument_of_latitude(phase_deg, alt_km, t_unix)
    r = radius_km(alt_km, ecc, u)
    i, om = math.radians(inc_deg), math.radians(raan_deg)
    cu, su = math.cos(u), math.sin(u)
    x = r * (math.cos(om) * cu - math.sin(om) * su * math.cos(i))
    y = r * (math.sin(om) * cu + math.cos(om) * su * math.cos(i))
    z = r * su * math.sin(i)
    return (x, y, z)


def gmst_rad(t_unix):
    d = (t_unix - J2000_UNIX) / 86400.0
    return math.radians((280.46061837 + 360.98564736629 * d) % 360.0)


def eci_to_ecef(pos, t_unix):
    th = gmst_rad(t_unix)
    c, s = math.cos(th), math.sin(th)
    x, y, z = pos
    return (x * c + y * s, -x * s + y * c, z)


def subpoint(pos_eci, t_unix):
    """(lat_deg, lon_deg, alt_km) of the point below the satellite."""
    x, y, z = eci_to_ecef(pos_eci, t_unix)
    r = math.sqrt(x * x + y * y + z * z)
    lat = math.degrees(math.asin(z / r))
    lon = math.degrees(math.atan2(y, x))
    return lat, lon, r - RE


def sun_vector(t_unix):
    """Unit vector Earth->Sun in ECI (low-precision solar position)."""
    d = (t_unix - J2000_UNIX) / 86400.0
    L = math.radians((280.460 + 0.9856474 * d) % 360)
    g = math.radians((357.528 + 0.9856003 * d) % 360)
    lam = L + math.radians(1.915) * math.sin(g) + math.radians(0.020) * math.sin(2 * g)
    return (math.cos(lam), math.sin(lam) * math.cos(OBLIQUITY), math.sin(lam) * math.sin(OBLIQUITY))


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def norm(a):
    return math.sqrt(dot(a, a))


def in_eclipse(pos, sun):
    """Cylindrical Earth shadow model."""
    d = dot(pos, sun)
    if d >= 0:
        return False
    perp = math.sqrt(max(0.0, dot(pos, pos) - d * d))
    return perp < RE


def sun_factor(pos, sun):
    """0..1 relative solar panel illumination (simplified incidence model)."""
    if in_eclipse(pos, sun):
        return 0.0
    r_hat_dot = dot(pos, sun) / norm(pos)
    return 0.72 + 0.28 * max(0.0, r_hat_dot)


def station_ecef(lat_deg, lon_deg, alt_m=0.0):
    r = RE + alt_m / 1000.0
    la, lo = math.radians(lat_deg), math.radians(lon_deg)
    return (r * math.cos(la) * math.cos(lo), r * math.cos(la) * math.sin(lo), r * math.sin(la))


def look_angles(sat_ecef, st_lat, st_lon, st_alt_m=0.0):
    """Azimuth (deg from north, clockwise), elevation (deg), slant range (km)."""
    gs = station_ecef(st_lat, st_lon, st_alt_m)
    rho = (sat_ecef[0] - gs[0], sat_ecef[1] - gs[1], sat_ecef[2] - gs[2])
    rng = norm(rho)
    la, lo = math.radians(st_lat), math.radians(st_lon)
    up = (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))
    east = (-math.sin(lo), math.cos(lo), 0.0)
    north = (-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la))
    el = math.degrees(math.asin(max(-1.0, min(1.0, dot(rho, up) / rng))))
    az = math.degrees(math.atan2(dot(rho, east), dot(rho, north))) % 360.0
    return az, el, rng


def fspl_db(range_km, freq_ghz=FREQ_GHZ):
    return 32.45 + 20 * math.log10(freq_ghz * 1000.0) + 20 * math.log10(max(range_km, 1.0))


def expected_signal_dbm(range_km, elevation_deg):
    """Nominal received power from the link budget (no faults, no noise).

    Below the horizon the level collapses by 6 dB per degree (clamped).
    """
    if elevation_deg >= 0:
        return EIRP_DBM + GS_GAIN_DBI - fspl_db(range_km) - LOSSES_DB
    base = EIRP_DBM + GS_GAIN_DBI - fspl_db(range_km) - LOSSES_DB
    return max(NO_SIGNAL_DBM, base + 6.0 * elevation_deg)


def best_station(sat_ecef, stations):
    """Return (station, az, el, range) with the highest elevation, or None."""
    best = None
    for st in stations:
        az, el, rng = look_angles(sat_ecef, st.latitude, st.longitude, st.altitude_m)
        if best is None or el > best[2]:
            best = (st, az, el, rng)
    return best


def ground_track(alt_km, ecc, inc_deg, raan_deg, phase_deg, t0_unix, duration_s, step_s):
    pts = []
    t = t0_unix
    while t <= t0_unix + duration_s:
        p = position_eci(alt_km, ecc, inc_deg, raan_deg, phase_deg, t)
        lat, lon, _ = subpoint(p, t)
        pts.append((lat, lon))
        t += step_s
    return pts
