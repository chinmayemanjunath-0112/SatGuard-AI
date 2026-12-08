import json

from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from alerts.models import Alert
from core.activity import log_activity
from core.context_processors import get_selected_satellite
from core.mongo import as_utc, clean
from core.permissions import capability_required
from satellites.models import Satellite

from . import analysis, assistant, llm, ml


@capability_required("view_ai")
def ai_page(request, tab="health"):
    return render(request, "ai_engine/analysis.html", {"tab": tab, "llm": llm.provider_info(), "model": ml.model_info()})


def ai_assistant_page(request):
    return ai_page(request, tab="assistant")


def _sat(request):
    sid = request.GET.get("satellite")
    return get_object_or_404(Satellite, satellite_id=sid) if sid else get_selected_satellite(request)


@capability_required("view_ai")
def api_health(request):
    sat = _sat(request)
    if not sat:
        return JsonResponse({"ok": False, "error": "No satellite."}, status=404)
    from telemetry import store

    doc = store.latest(sat.satellite_id)
    ana = analysis.latest_analysis(sat.satellite_id) if doc else None
    open_alerts = list(Alert.objects.filter(satellite=sat).exclude(status="RESOLVED").exclude(severity="INFO"))
    summary = analysis.health_summary(sat, doc, ana, open_alerts)
    scores = analysis.recent_scores(sat.satellite_id, 150)
    hist = analysis.anomaly_history(sat.satellite_id, limit=25)
    fleet = {s.satellite_id: analysis.anomaly_counts_by_subsystem(s.satellite_id) for s in Satellite.objects.exclude(status="OFFLINE")}
    return JsonResponse({
        "ok": True, "satellite": sat.satellite_id, "summary": summary,
        "analysis": clean(ana),
        "scores": {"labels": [as_utc(s["timestamp"]).isoformat() for s in scores], "anomaly": [s["anomaly_score"] for s in scores],
                   "health": [s["health_score"] for s in scores], "flags": [s["is_anomaly"] for s in scores]},
        "threshold": ana["threshold"] if ana else 0.5,
        "history": [{"time": as_utc(h["timestamp"]).isoformat(), "subsystem": h.get("subsystem"), "score": h["anomaly_score"],
                     "parameter": (h["top_parameters"][0]["parameter"] if h["top_parameters"] else None),
                     "z": (h["top_parameters"][0]["z"] if h["top_parameters"] else None),
                     "value": (h["top_parameters"][0]["value"] if h["top_parameters"] else None)} for h in hist],
        "by_subsystem": analysis.anomaly_counts_by_subsystem(sat.satellite_id),
        "fleet_by_subsystem": fleet, "model": ml.model_info(),
    })


@capability_required("view_ai")
@require_POST
def api_chat(request):
    # The browser sends multipart form data (SG.post); API clients may send JSON. Never touch request.body for
    # form posts: Django has already consumed the stream while checking the CSRF token.
    if (request.content_type or "").startswith("application/json"):
        try:
            payload = json.loads(request.body or b"{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "Invalid JSON body."}, status=400)
    else:
        payload = request.POST
    question = (payload.get("message") or "").strip()
    if not question:
        return JsonResponse({"ok": False, "error": "Please type a question."}, status=400)
    if len(question) > 1000:
        return JsonResponse({"ok": False, "error": "Question is too long (max 1000 characters)."}, status=400)
    sat = None
    if payload.get("satellite"):
        sat = Satellite.objects.filter(satellite_id=payload["satellite"]).first()
    sat = sat or get_selected_satellite(request)
    result = assistant.ask(request.user, question, sat)
    return JsonResponse({"ok": True, **result})


@capability_required("view_ai")
def api_chat_history(request):
    return JsonResponse({"ok": True, "messages": assistant.history(request.user), "llm": llm.provider_info()})


@capability_required("view_ai")
@require_POST
def api_chat_clear(request):
    n = assistant.clear_history(request.user)
    log_activity(request.user, "CHAT_CLEAR", f"{n} messages", request)
    return JsonResponse({"ok": True, "deleted": n})


@capability_required("retrain_model")
@require_POST
def api_retrain(request):
    """Retrain the Isolation Forest on freshly generated simulated telemetry (takes a few seconds)."""
    try:
        hours = max(12, min(96, int(request.POST.get("hours", 48))))
    except ValueError:
        return JsonResponse({"ok": False, "error": "hours must be a number"}, status=400)
    bundle = ml.train(hours=hours)
    log_activity(request.user, "MODEL_RETRAIN", f"v{bundle['version']} f1={bundle['metrics']['f1']}", request)
    return JsonResponse({"ok": True, "model": ml.model_info()})
