"""Variables available in every template (sidebar, top bar, role-aware controls)."""
from core import mongo
from core.permissions import capabilities_for, role_of


def get_selected_satellite(request):
    """The satellite chosen in the top bar (stored in the session)."""
    from satellites.models import Satellite

    if not request.user.is_authenticated:
        return None
    sid = request.session.get("satellite_id")
    sat = Satellite.objects.filter(pk=sid).first() if sid else None
    if sat is None:
        sat = Satellite.objects.exclude(status="OFFLINE").order_by("satellite_id").first() or Satellite.objects.order_by("satellite_id").first()
        if sat:
            request.session["satellite_id"] = sat.pk
    return sat


def global_context(request):
    if not request.user.is_authenticated:
        return {}
    from alerts.models import Alert
    from satellites.models import Satellite
    from telemetry.models import SimulationState

    return {
        "caps": capabilities_for(request.user),
        "user_role": role_of(request.user),
        "all_satellites": Satellite.objects.order_by("satellite_id"),
        "selected_satellite": get_selected_satellite(request),
        "open_alert_count": Alert.objects.exclude(status="RESOLVED").count(),
        "sim_state": SimulationState.load(),
        "mongo_status": mongo.mongo_status(),
    }
