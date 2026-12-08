from datetime import datetime, time, timezone

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from core.context_processors import get_selected_satellite
from core.permissions import capability_required
from satellites.models import Satellite

from . import executor
from .models import Command


def _parse_date(val, end=False):
    try:
        d = datetime.strptime(val, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
    return datetime.combine(d, time.max if end else time.min, tzinfo=timezone.utc)


def _history(request):
    qs = Command.objects.select_related("satellite", "issued_by")
    f = {k: request.GET.get(k, "").strip() for k in ("satellite", "status", "q", "from", "to")}
    if f["satellite"]:
        qs = qs.filter(satellite__satellite_id=f["satellite"])
    if f["status"] in dict(Command.STATUS):
        qs = qs.filter(status=f["status"])
    if f["q"]:
        qs = qs.filter(Q(command_type__icontains=f["q"].replace(" ", "_")) | Q(result_message__icontains=f["q"]) |
                       Q(issued_by__username__icontains=f["q"]) | Q(satellite__satellite_id__icontains=f["q"]))
    if (d := _parse_date(f["from"])):
        qs = qs.filter(issued_at__gte=d)
    if (d := _parse_date(f["to"], end=True)):
        qs = qs.filter(issued_at__lte=d)
    return qs, f


def _row(c):
    return {"id": c.pk, "satellite": c.satellite.satellite_id, "command": c.get_command_type_display(), "type": c.command_type,
            "status": c.status, "result": c.result_message, "operator": c.issued_by.username if c.issued_by else "-",
            "issued_at": c.issued_at.isoformat(), "executed_at": c.executed_at.isoformat() if c.executed_at else None}


@capability_required("view_telemetry")
def command_center(request):
    qs, f = _history(request)
    page = Paginator(qs, 15).get_page(request.GET.get("page"))
    sat = get_selected_satellite(request)
    groups = {}
    for c in executor.CATALOG:
        groups.setdefault(c["group"], []).append(dict(c, label=dict(Command.TYPES)[c["type"]]))
    return render(request, "commands/center.html", {
        "groups": groups, "page": page, "f": f, "satellites": Satellite.objects.all(), "sat": sat,
        "statuses": Command.STATUS})


@capability_required("execute_commands")
@require_POST
def api_execute(request):
    """Execute a simulated command. Permission is enforced by the decorator (ADMIN / OPERATOR only)."""
    sat = get_object_or_404(Satellite, pk=request.POST.get("satellite"))
    ctype = request.POST.get("command", "")
    if ctype not in executor.VALID_TYPES:
        return JsonResponse({"ok": False, "error": "Unknown command."}, status=400)
    cmd = executor.execute(request.user, sat, ctype, request)
    sat.refresh_from_db()
    return JsonResponse({"ok": cmd.status == "SUCCESS", "status": cmd.status, "message": cmd.result_message, "command": _row(cmd),
                         "state": {"mode": sat.operating_mode, "payload": sat.payload_active, "power_saving": sat.power_saving,
                                   "scenario": sat.scenario}},
                        status=200)


@capability_required("view_telemetry")
def api_history(request):
    qs, _ = _history(request)
    return JsonResponse({"ok": True, "commands": [_row(c) for c in qs[:15]]})


@capability_required("view_telemetry")
def api_state(request, pk):
    sat = get_object_or_404(Satellite, pk=pk)
    return JsonResponse({"ok": True, "satellite": sat.satellite_id, "mode": sat.operating_mode, "payload": sat.payload_active,
                         "power_saving": sat.power_saving, "scenario": sat.scenario, "status": sat.status,
                         "subsystems": {s.subsystem: s.status for s in sat.subsystems.all()}})
