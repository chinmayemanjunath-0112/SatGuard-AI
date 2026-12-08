from datetime import datetime, timezone

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.forms import ModelForm

from core import mongo
from core.activity import log_activity
from core.context_processors import get_selected_satellite
from core.mongo import clean
from core.permissions import capability_required
from satellites.models import Satellite
from telemetry import store

from . import services
from .models import GroundStation


class StationForm(ModelForm):
    class Meta:
        model = GroundStation
        fields = ["code", "name", "latitude", "longitude", "altitude_m", "min_elevation_deg", "antenna_diameter_m", "active", "is_primary"]

    def clean(self):
        c = super().clean()
        if c.get("latitude") is not None and not -90 <= c["latitude"] <= 90:
            self.add_error("latitude", "Latitude must be between -90 and 90.")
        if c.get("longitude") is not None and not -180 <= c["longitude"] <= 180:
            self.add_error("longitude", "Longitude must be between -180 and 180.")
        if c.get("min_elevation_deg") is not None and not 0 <= c["min_elevation_deg"] <= 45:
            self.add_error("min_elevation_deg", "Minimum elevation must be between 0 and 45 degrees.")
        return c


def _pick(request):
    sat = get_selected_satellite(request)
    if request.GET.get("satellite"):
        sat = get_object_or_404(Satellite, satellite_id=request.GET["satellite"])
    code = request.GET.get("station")
    stations = GroundStation.objects.all()
    station = stations.filter(code=code).first() if code else None
    return sat, station or stations.filter(is_primary=True).first() or stations.first()


@capability_required("view_telemetry")
def overview(request):
    sat, station = _pick(request)
    return render(request, "ground_station/overview.html", {"sat": sat, "station": station, "stations": GroundStation.objects.all()})


@capability_required("view_telemetry")
def api_status(request):
    sat, station = _pick(request)
    if not sat or not station:
        return JsonResponse({"ok": False, "error": "Select a satellite and make sure a ground station exists."}, status=404)
    t = services.sim_now_unix()
    g = services.current_geometry(sat, station, t)
    doc = store.latest(sat.satellite_id)
    status = doc["comm_status"] if doc else "UNKNOWN"
    in_contact = status in ("CONNECTED", "DEGRADED") and (doc or {}).get("ground_station") == station.code
    passes = services.predict_passes(sat, station, t)
    # current / next communication window
    now_pass = next((p for p in passes if p["aos"] <= t <= p["los"]), None)
    nxt = next((p for p in passes if p["aos"] > t), None)
    fmt = lambda u: datetime.fromtimestamp(u, tz=timezone.utc).isoformat()  # noqa: E731
    all_sites = [{"code": s.code, "name": s.name, "lat": s.latitude, "lon": s.longitude} for s in GroundStation.objects.all()]
    return JsonResponse({
        "ok": True, "simulated": True, "satellite": sat.satellite_id, "sat_name": sat.name,
        "station": {"code": station.code, "name": station.name, "lat": station.latitude, "lon": station.longitude,
                    "alt_m": station.altitude_m, "min_el": station.min_elevation_deg, "dish_m": station.antenna_diameter_m},
        "stations": all_sites, "azimuth": round(g["azimuth"], 1), "elevation": round(g["elevation"], 1),
        "range_km": round(g["range_km"], 0), "visible": g["visible"], "above_horizon": g["above_horizon"],
        "signal_dbm": doc["signal_strength_dbm"] if doc else None, "expected_dbm": round(g["expected_signal_dbm"], 1),
        "snr_db": doc["snr_db"] if doc else None, "comm_status": status, "in_contact": in_contact,
        "downlink": "ACTIVE" if in_contact and doc["data_rate_kbps"] > 0 else "IDLE",
        "uplink": "AVAILABLE" if in_contact and status != "LOST" else "UNAVAILABLE",
        "data_rate_kbps": doc["data_rate_kbps"] if doc else 0,
        "current_window": {"aos": fmt(now_pass["aos"]), "los": fmt(now_pass["los"]), "max_el": round(now_pass["max_el"], 1)} if now_pass else None,
        "next_window": {"aos": fmt(nxt["aos"]), "los": fmt(nxt["los"]), "max_el": round(nxt["max_el"], 1),
                        "duration_s": round(nxt["duration_s"]), "in_s": round(nxt["aos"] - t)} if nxt else None,
        "passes": [{"aos": fmt(p["aos"]), "los": fmt(p["los"]), "max_el": round(p["max_el"], 1), "duration_s": round(p["duration_s"]),
                    "aos_az": round(p["aos_az"]), "los_az": round(p["los_az"]), "track": p["track"][::2]} for p in passes],
        "sub_lat": doc["latitude"] if doc else None, "sub_lon": doc["longitude"] if doc else None,
        "sim_clock": fmt(t),
    })


@capability_required("view_telemetry")
def api_logs(request):
    """Connection history (AOS/LOS) and communication event logs from MongoDB."""
    q = {}
    sid = request.GET.get("satellite")
    if sid:
        q["satellite_id"] = sid
    if request.GET.get("station"):
        q["station_code"] = request.GET["station"]
    logs = list(mongo.col(mongo.COMM_LOGS).find(q).sort("timestamp", -1).limit(40))
    return JsonResponse({"ok": True, "simulated": True, "logs": [clean(x) for x in logs]})


# ---- station CRUD (administrators) ----
@capability_required("manage_stations")
def station_create(request):
    form = StationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        st = form.save()
        log_activity(request.user, "STATION_CREATE", st.code, request)
        messages.success(request, f"Ground station {st.code} created.")
        return redirect("ground_station:overview")
    return render(request, "ground_station/form.html", {"form": form, "title": "Add ground station"})


@capability_required("manage_stations")
def station_update(request, pk):
    st = get_object_or_404(GroundStation, pk=pk)
    form = StationForm(request.POST or None, instance=st)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request.user, "STATION_UPDATE", st.code, request)
        messages.success(request, f"Ground station {st.code} updated.")
        return redirect("ground_station:overview")
    return render(request, "ground_station/form.html", {"form": form, "title": f"Edit {st.code}", "station": st})


@capability_required("manage_stations")
def station_delete(request, pk):
    st = get_object_or_404(GroundStation, pk=pk)
    if request.method == "POST":
        code = st.code
        st.delete()
        log_activity(request.user, "STATION_DELETE", code, request)
        messages.success(request, f"Ground station {code} deleted.")
        return redirect("ground_station:overview")
    return render(request, "ground_station/confirm_delete.html", {"station": st})
