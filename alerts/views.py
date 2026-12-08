from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import log_activity
from core.permissions import capability_required
from satellites.models import Satellite

from .models import Alert


def _filtered(request):
    qs = Alert.objects.select_related("satellite", "acknowledged_by", "resolved_by")
    f = {"severity": request.GET.get("severity", ""), "status": request.GET.get("status", ""),
         "satellite": request.GET.get("satellite", ""), "category": request.GET.get("category", ""),
         "q": request.GET.get("q", "").strip()}
    if f["severity"] in dict(Alert.SEVERITY):
        qs = qs.filter(severity=f["severity"])
    if f["status"] == "ACTIVE":
        qs = qs.exclude(status="RESOLVED")
    elif f["status"] in dict(Alert.STATUS):
        qs = qs.filter(status=f["status"])
    if f["satellite"]:
        qs = qs.filter(satellite__satellite_id=f["satellite"])
    if f["category"] in dict(Alert.CATEGORY):
        qs = qs.filter(category=f["category"])
    if f["q"]:
        qs = qs.filter(Q(title__icontains=f["q"]) | Q(message__icontains=f["q"]) | Q(satellite__satellite_id__icontains=f["q"]))
    return qs, f


@capability_required("view_alerts")
def alert_list(request):
    qs, f = _filtered(request)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    counts = {"critical": Alert.objects.filter(severity="CRITICAL").exclude(status="RESOLVED").count(),
              "warning": Alert.objects.filter(severity="WARNING").exclude(status="RESOLVED").count(),
              "info": Alert.objects.filter(severity="INFO").exclude(status="RESOLVED").count(),
              "resolved": Alert.objects.filter(status="RESOLVED").count()}
    return render(request, "alerts/list.html", {
        "page": page, "f": f, "counts": counts, "satellites": Satellite.objects.all(),
        "categories": Alert.CATEGORY, "severities": Alert.SEVERITY, "statuses": Alert.STATUS})


@capability_required("view_alerts")
def alert_detail(request, pk):
    alert = get_object_or_404(Alert.objects.select_related("satellite", "acknowledged_by", "resolved_by"), pk=pk)
    related = Alert.objects.filter(satellite=alert.satellite, rule=alert.rule).exclude(pk=alert.pk)[:8]
    return render(request, "alerts/detail.html", {"alert": alert, "related": related})


def _act(request, pk, action):
    alert = get_object_or_404(Alert, pk=pk)
    now = timezone.now()
    if action == "ack":
        if alert.status == "OPEN":
            alert.status, alert.acknowledged_by, alert.acknowledged_at = "ACKNOWLEDGED", request.user, now
            alert.save()
            log_activity(request.user, "ALERT_ACK", f"#{alert.pk} {alert.title}", request)
    elif alert.status != "RESOLVED":
        alert.status, alert.resolved_by, alert.resolved_at, alert.auto_resolved = "RESOLVED", request.user, now, False
        alert.save()
        log_activity(request.user, "ALERT_RESOLVE", f"#{alert.pk} {alert.title}", request)
    return alert


@capability_required("ack_alerts")
@require_POST
def alert_ack(request, pk):
    alert = _act(request, pk, "ack")
    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"ok": True, "status": alert.status})
    messages.success(request, f"Alert #{alert.pk} acknowledged.")
    return redirect(request.POST.get("next") or "alerts:list")


@capability_required("ack_alerts")
@require_POST
def alert_resolve(request, pk):
    alert = _act(request, pk, "resolve")
    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"ok": True, "status": alert.status})
    messages.success(request, f"Alert #{alert.pk} resolved.")
    return redirect(request.POST.get("next") or "alerts:list")


@capability_required("ack_alerts")
@require_POST
def alert_ack_all(request):
    n = Alert.objects.filter(status="OPEN").update(status="ACKNOWLEDGED", acknowledged_by=request.user, acknowledged_at=timezone.now())
    log_activity(request.user, "ALERT_ACK_ALL", f"{n} alerts", request)
    messages.success(request, f"{n} alert(s) acknowledged.")
    return redirect("alerts:list")


@capability_required("view_alerts")
def api_summary(request):
    """Notification badge + dropdown content (polled by base.js)."""
    active = Alert.objects.exclude(status="RESOLVED").select_related("satellite")
    latest = [{"id": a.pk, "severity": a.severity, "title": a.title, "satellite": a.satellite.satellite_id, "status": a.status,
               "time": a.last_seen.isoformat()} for a in active.order_by("-last_seen")[:6]]
    return JsonResponse({"ok": True, "open": active.count(), "critical": active.filter(severity="CRITICAL").count(),
                         "unacknowledged": active.filter(status="OPEN").count(), "latest": latest})
