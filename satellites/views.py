from django.contrib import messages
from django.db.models import ProtectedError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from alerts.engine import info_alert
from alerts.models import Alert
from commands.models import Command
from core.activity import log_activity
from core.permissions import capability_required
from telemetry.models import SimulationState

from .forms import SatelliteForm
from .models import Satellite


@capability_required("view_telemetry")
def satellite_list(request):
    sats = list(Satellite.objects.all())
    for s in sats:
        s.level_cached = s.level
    return render(request, "satellites/list.html", {"satellites": sats})


@capability_required("view_telemetry")
def satellite_detail(request, pk):
    sat = get_object_or_404(Satellite, pk=pk)
    return render(request, "satellites/detail.html", {
        "sat": sat, "subsystems": sat.subsystems.all(),
        "alerts": Alert.objects.filter(satellite=sat)[:8],
        "commands": Command.objects.filter(satellite=sat).select_related("issued_by")[:8],
        "missions": sat.missions.all()[:5],
    })


@capability_required("manage_satellites")
def satellite_create(request):
    form = SatelliteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        sat = form.save()
        log_activity(request.user, "SATELLITE_CREATE", sat.satellite_id, request)
        messages.success(request, f"Satellite {sat.satellite_id} created.")
        return redirect("satellites:detail", pk=sat.pk)
    return render(request, "satellites/form.html", {"form": form, "title": "Add satellite"})


@capability_required("manage_satellites")
def satellite_update(request, pk):
    sat = get_object_or_404(Satellite, pk=pk)
    form = SatelliteForm(request.POST or None, instance=sat)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request.user, "SATELLITE_UPDATE", sat.satellite_id, request)
        messages.success(request, f"Satellite {sat.satellite_id} updated.")
        return redirect("satellites:detail", pk=sat.pk)
    return render(request, "satellites/form.html", {"form": form, "title": f"Edit {sat.satellite_id}", "sat": sat})


@capability_required("manage_satellites")
def satellite_delete(request, pk):
    sat = get_object_or_404(Satellite, pk=pk)
    if request.method == "POST":
        try:
            sid = sat.satellite_id
            sat.delete()
        except ProtectedError:
            messages.error(request, "This satellite has missions. Delete or reassign them first.")
            return redirect("satellites:detail", pk=pk)
        log_activity(request.user, "SATELLITE_DELETE", sid, request)
        messages.success(request, f"Satellite {sid} deleted (its MongoDB telemetry is kept for audit).")
        request.session.pop("satellite_id", None)
        return redirect("satellites:list")
    return render(request, "satellites/confirm_delete.html", {"sat": sat})


@capability_required("view_telemetry")
@require_POST
def select_satellite(request):
    """Top-bar satellite switcher: stores the choice in the session."""
    sat = get_object_or_404(Satellite, pk=request.POST.get("satellite"))
    request.session["satellite_id"] = sat.pk
    nxt = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        nxt = "/"
    return redirect(nxt)


@capability_required("view_telemetry")
def settings_page(request):
    """Settings: simulation control, fault injection, links to satellite / station / user admin."""
    return render(request, "satellites/settings.html", {
        "satellites": Satellite.objects.all(), "scenarios": Satellite.SCENARIO_CHOICES, "state": SimulationState.load(),
        "speeds": ["1", "5", "20", "60", "120", "200"],
    })


@capability_required("control_simulation")
@require_POST
def set_scenario(request, pk):
    """Inject / clear a simulated fault ('operating condition') on a satellite."""
    sat = get_object_or_404(Satellite, pk=pk)
    scenario = request.POST.get("scenario", "NOMINAL")
    if scenario not in dict(Satellite.SCENARIO_CHOICES):
        return JsonResponse({"ok": False, "error": "Unknown scenario."}, status=400) if "/api/" in request.path else redirect("satellites:settings")
    sat.scenario = scenario
    sat.fault_started_unix = None if scenario == "NOMINAL" else SimulationState.load().sim_clock.timestamp()
    sat.save(update_fields=["scenario", "fault_started_unix"])
    from django.utils import timezone

    info_alert(sat, f"Simulation scenario set: {dict(Satellite.SCENARIO_CHOICES)[scenario]}",
               f"{request.user.username} changed the simulated operating condition.", timezone.now(), rule="SCENARIO")
    log_activity(request.user, "SCENARIO", f"{sat.satellite_id} -> {scenario}", request)
    messages.success(request, f"{sat.satellite_id}: scenario set to {dict(Satellite.SCENARIO_CHOICES)[scenario]}.")
    return redirect(request.POST.get("next") or "satellites:settings")
