"""3D orbit page. The backend supplies orbital elements + live telemetry;
the browser propagates the (simulated) orbits with the same formulas as core/orbital.py."""
from django.http import JsonResponse
from django.shortcuts import render

from core import orbital as orb
from core.permissions import capability_required
from ground_station.models import GroundStation
from satellites.models import Satellite
from telemetry import store
from telemetry.models import SimulationState


@capability_required("view_telemetry")
def orbit_view(request):
    return render(request, "orbit/orbit.html")


@capability_required("view_telemetry")
def api_state(request):
    state = SimulationState.load()
    t = state.sim_clock.timestamp()
    sats = []
    for s in Satellite.objects.all():
        pos = orb.position_eci(s.altitude_km, s.eccentricity, s.inclination_deg, s.raan_deg, s.phase_deg, t)
        lat, lon, alt = orb.subpoint(pos, t)
        u = orb.argument_of_latitude(s.phase_deg, s.altitude_km, t)
        doc = store.latest(s.satellite_id) if s.status != "OFFLINE" else None
        sats.append({
            "id": s.pk, "satellite_id": s.satellite_id, "name": s.name, "status": s.status, "level": s.level,
            "elements": {"alt_km": s.altitude_km, "ecc": s.eccentricity, "inc_deg": s.inclination_deg,
                         "raan_deg": s.raan_deg, "phase_deg": s.phase_deg},
            "period_min": round(orb.orbit_period_s(s.altitude_km) / 60, 2),
            "lat": round(lat, 3), "lon": round(lon, 3), "alt_km": round(alt, 2),
            "velocity_kms": round(orb.velocity_kms(s.altitude_km, s.eccentricity, u), 4),
            "telemetry": {k: doc.get(k) for k in ("battery_pct", "temp_internal", "signal_strength_dbm", "comm_status", "in_eclipse", "operating_mode")} if doc else None,
            "health": s.health_score,
        })
    return JsonResponse({
        "ok": True, "simulated": True, "sim_unix": t, "speed": state.speed, "running": state.is_running,
        "constants": {"mu": orb.MU, "re": orb.RE, "epoch_unix": orb.EPOCH_UNIX, "j2000_unix": orb.J2000_UNIX},
        "satellites": sats,
        "stations": [{"code": g.code, "name": g.name, "lat": g.latitude, "lon": g.longitude} for g in GroundStation.objects.filter(active=True)],
    })
