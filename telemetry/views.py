"""Telemetry monitoring page + JSON endpoints used by the live dashboard."""
import csv
from datetime import datetime, timezone

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from alerts.models import Alert
from core.activity import log_activity
from core.context_processors import get_selected_satellite
from core.mongo import as_utc
from core.permissions import capability_required
from satellites.models import Satellite

from . import engine, store
from .models import SimulationState


def _sat_from_request(request):
    sid = request.GET.get("satellite")
    if sid:
        return get_object_or_404(Satellite, satellite_id=sid)
    return get_selected_satellite(request)


def _parse_dt(val):
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@capability_required("view_telemetry")
def monitoring(request):
    groups = {}
    for key, (label, unit, group) in store.PARAMETERS.items():
        groups.setdefault(group, []).append({"key": key, "label": label, "unit": unit})
    import json

    param_json = json.dumps({k: {"label": v[0], "unit": v[1], "group": v[2]} for k, v in store.PARAMETERS.items()})
    return render(request, "telemetry/monitoring.html", {"param_groups": groups, "ranges": store.RANGES,
                                                         "state": SimulationState.load(), "param_json": param_json})


@capability_required("view_telemetry")
@require_POST
def api_tick(request):
    """Called every few seconds by base.js. Advances the simulation (rate limited) and returns status."""
    summary = engine.tick()
    summary["open_alerts"] = Alert.objects.exclude(status="RESOLVED").count()
    summary["critical_alerts"] = Alert.objects.filter(status="OPEN", severity="CRITICAL").count()
    summary["ok"] = True
    return JsonResponse(summary)


@capability_required("view_telemetry")
def api_latest(request):
    sat = _sat_from_request(request)
    if not sat:
        return JsonResponse({"ok": False, "error": "No satellite."}, status=404)
    doc = store.latest(sat.satellite_id)
    return JsonResponse({"ok": True, "satellite": sat.satellite_id, "status": sat.status, "level": sat.level,
                         "health": sat.health_score, "telemetry": store.to_json(doc)})


@capability_required("view_telemetry")
def api_history(request):
    sat = _sat_from_request(request)
    if not sat:
        return JsonResponse({"ok": False, "error": "No satellite."}, status=404)
    param = request.GET.get("parameter", "battery_pct")
    if param not in store.PARAMETERS:
        return JsonResponse({"ok": False, "error": f"Unknown parameter '{param}'."}, status=400)
    start, end = store.parse_range(request.GET.get("range", "1h"), sat.satellite_id, _parse_dt(request.GET.get("from")), _parse_dt(request.GET.get("to")))
    docs = store.query_range(sat.satellite_id, start, end, fields=[param, "comm_status", "in_eclipse"])
    st = store.stats_for(docs, param)
    pts = store.downsample(docs, 400)
    return JsonResponse({"ok": True, "satellite": sat.satellite_id, "parameter": param, "label": store.PARAMETERS[param][0],
                         "unit": store.PARAMETERS[param][1], "labels": [as_utc(d["timestamp"]).isoformat() for d in pts],
                         "values": store.series(pts, param), "stats": st, "samples": len(docs)})


@capability_required("view_telemetry")
def api_stats(request):
    """Min / max / average of every parameter for the selected window."""
    sat = _sat_from_request(request)
    if not sat:
        return JsonResponse({"ok": False, "error": "No satellite."}, status=404)
    start, end = store.parse_range(request.GET.get("range", "1h"), sat.satellite_id, _parse_dt(request.GET.get("from")), _parse_dt(request.GET.get("to")))
    docs = store.query_range(sat.satellite_id, start, end, fields=list(store.PARAMETERS))
    out = {k: dict(store.stats_for(docs, k), label=v[0], unit=v[1], group=v[2]) for k, v in store.PARAMETERS.items()}
    return JsonResponse({"ok": True, "satellite": sat.satellite_id, "samples": len(docs), "stats": out})


@capability_required("view_telemetry")
def export_csv(request):
    sat = _sat_from_request(request)
    if not sat:
        return HttpResponse("No satellite", status=404)
    start, end = store.parse_range(request.GET.get("range", "1h"), sat.satellite_id, _parse_dt(request.GET.get("from")), _parse_dt(request.GET.get("to")))
    wanted = [p for p in request.GET.get("parameters", "").split(",") if p in store.PARAMETERS] or list(store.PARAMETERS)
    cols = ["timestamp"] + wanted + ["comm_status", "in_eclipse", "operating_mode"]
    docs = store.query_range(sat.satellite_id, start, end, fields=cols, limit=50000)
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{sat.satellite_id}_telemetry.csv"'
    w = csv.writer(resp)
    w.writerow(cols)
    for d in docs:
        w.writerow([as_utc(d["timestamp"]).isoformat() if c == "timestamp" else d.get(c, "") for c in cols])
    log_activity(request.user, "EXPORT_CSV", f"{sat.satellite_id} telemetry ({len(docs)} rows)", request)
    return resp


@capability_required("control_simulation")
@require_POST
def api_sim_control(request):
    """Start / stop the simulation and change its speed."""
    state = SimulationState.load()
    action = request.POST.get("action", "")
    if action == "start":
        state.is_running, state.last_real_tick = True, None
    elif action == "stop":
        state.is_running = False
    elif action == "speed":
        try:
            speed = float(request.POST.get("speed", ""))
        except ValueError:
            return JsonResponse({"ok": False, "error": "Speed must be a number."}, status=400)
        if not 1 <= speed <= settings.SIM_MAX_SPEED:
            return JsonResponse({"ok": False, "error": f"Speed must be between 1 and {settings.SIM_MAX_SPEED:.0f}."}, status=400)
        state.speed = speed
    else:
        return JsonResponse({"ok": False, "error": "Unknown action."}, status=400)
    state.save()
    log_activity(request.user, "SIM_CONTROL", f"{action} speed={state.speed}", request)
    return JsonResponse({"ok": True, "running": state.is_running, "speed": state.speed})
