from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render

from alerts.models import Alert
from commands.models import Command
from core.permissions import capability_required
from missions.models import Mission
from satellites.models import Satellite

from . import services


@capability_required("view_telemetry")
def home(request):
    ov = services.fleet_overview()
    initial = {**ov, "activity": services.recent_activity()}
    return render(request, "dashboard/home.html", {"stats": ov["stats"], "cards": ov["cards"], "initial": initial})


@capability_required("view_telemetry")
def api_overview(request):
    ov = services.fleet_overview()
    return JsonResponse({"ok": True, **ov, "activity": services.recent_activity()})


@capability_required("view_telemetry")
def search(request):
    q = request.GET.get("q", "").strip()
    res = {}
    if q:
        res["satellites"] = Satellite.objects.filter(Q(satellite_id__icontains=q) | Q(name__icontains=q) | Q(description__icontains=q))[:20]
        res["missions"] = Mission.objects.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(objective__icontains=q)).select_related("satellite")[:20]
        res["alerts"] = Alert.objects.filter(Q(title__icontains=q) | Q(message__icontains=q)).select_related("satellite")[:20]
        res["commands"] = Command.objects.filter(Q(result_message__icontains=q) | Q(command_type__icontains=q.replace(" ", "_"))).select_related("satellite")[:20]
    total = sum(len(v) for v in res.values())
    return render(request, "dashboard/search.html", {"q": q, "results": res, "total": total})
