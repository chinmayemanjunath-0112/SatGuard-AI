from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render

from core.context_processors import get_selected_satellite
from core.permissions import capability_required
from satellites.models import Satellite

from .services import build_state


@capability_required("view_telemetry")
def twin_view(request):
    return render(request, "digital_twin/twin.html", {"sat": get_selected_satellite(request)})


@capability_required("view_telemetry")
def api_state(request):
    sid = request.GET.get("satellite")
    sat = get_object_or_404(Satellite, satellite_id=sid) if sid else get_selected_satellite(request)
    if not sat:
        return JsonResponse({"ok": False, "error": "No satellite."}, status=404)
    return JsonResponse({"ok": True, "state": build_state(sat)})
