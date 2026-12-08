import csv
from datetime import datetime, time, timedelta, timezone

from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ai_engine import assistant
from core.activity import log_activity
from core.context_processors import get_selected_satellite
from core.permissions import capability_required
from satellites.models import Satellite

from . import analytics, pdf
from .forms import AssignmentForm, MissionForm
from .models import Mission, MissionAssignment


@capability_required("view_missions")
def mission_list(request):
    qs = Mission.objects.select_related("satellite", "created_by")
    status = request.GET.get("status", "")
    if status in dict(Mission.STATUS):
        qs = qs.filter(status=status)
    return render(request, "missions/list.html", {"missions": qs, "status": status, "statuses": Mission.STATUS})


@capability_required("view_missions")
def mission_detail(request, pk):
    m = get_object_or_404(Mission.objects.select_related("satellite"), pk=pk)
    ctx = {"mission": m, "assignments": m.assignments.select_related("user"),
           "assign_form": AssignmentForm(mission=m)}
    return render(request, "missions/detail.html", ctx)


@capability_required("manage_missions")
def mission_create(request):
    form = MissionForm(request.POST or None, initial={"satellite": get_selected_satellite(request), "status": "PLANNED"})
    if request.method == "POST" and form.is_valid():
        m = form.save(commit=False)
        m.created_by = request.user
        m.save()
        log_activity(request.user, "MISSION_CREATE", m.code, request)
        messages.success(request, f"Mission {m.code} created.")
        return redirect("missions:detail", pk=m.pk)
    return render(request, "missions/form.html", {"form": form, "title": "Create mission"})


@capability_required("manage_missions")
def mission_update(request, pk):
    m = get_object_or_404(Mission, pk=pk)
    form = MissionForm(request.POST or None, instance=m)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request.user, "MISSION_UPDATE", m.code, request)
        messages.success(request, f"Mission {m.code} updated.")
        return redirect("missions:detail", pk=m.pk)
    return render(request, "missions/form.html", {"form": form, "title": f"Edit {m.code}", "mission": m})


@capability_required("manage_missions")
def mission_delete(request, pk):
    m = get_object_or_404(Mission, pk=pk)
    if request.method == "POST":
        code = m.code
        m.delete()
        log_activity(request.user, "MISSION_DELETE", code, request)
        messages.success(request, f"Mission {code} deleted.")
        return redirect("missions:list")
    return render(request, "missions/confirm_delete.html", {"mission": m})


@capability_required("manage_missions")
@require_POST
def assignment_add(request, pk):
    m = get_object_or_404(Mission, pk=pk)
    form = AssignmentForm(request.POST, mission=m)
    if form.is_valid():
        a = form.save(commit=False)
        a.mission = m
        a.save()
        log_activity(request.user, "MISSION_ASSIGN", f"{a.user.username} -> {m.code}", request)
        messages.success(request, f"{a.user.username} assigned.")
    else:
        messages.error(request, "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect("missions:detail", pk=m.pk)


@capability_required("manage_missions")
@require_POST
def assignment_remove(request, pk, apk):
    a = get_object_or_404(MissionAssignment, pk=apk, mission_id=pk)
    a.delete()
    messages.success(request, "Assignment removed.")
    return redirect("missions:detail", pk=pk)


@capability_required("view_missions")
def api_mission_metrics(request, pk):
    m = get_object_or_404(Mission.objects.select_related("satellite"), pk=pk)
    data = analytics.period_metrics(m.satellite, m.start_time, m.window_end)
    return JsonResponse({"ok": True, "simulated": True, "mission": {"code": m.code, "name": m.name, "status": m.status, "duration_h": round(m.duration.total_seconds() / 3600, 2)},
                         "metrics": analytics.to_jsonable(data)})


@capability_required("generate_reports")
def api_mission_summary(request, pk):
    m = get_object_or_404(Mission.objects.select_related("satellite"), pk=pk)
    data = analytics.period_metrics(m.satellite, m.start_time, m.window_end, 60)
    facts = f"Mission {m.code} '{m.name}' ({m.status}). Objective: {m.objective}\n" + analytics.metrics_as_text(m.satellite, m.code, data)
    text, source = assistant.summarize_text(facts, "Write a concise natural-language mission summary for the mission report. Mention whether the objective could be assessed from the data.")
    return JsonResponse({"ok": True, "summary": text, "source": source})


@capability_required("generate_reports")
def mission_csv(request, pk):
    m = get_object_or_404(Mission.objects.select_related("satellite"), pk=pk)
    return _metrics_csv(request, m.satellite, m.start_time, m.window_end, m.code)


@capability_required("generate_reports")
def mission_pdf(request, pk):
    m = get_object_or_404(Mission.objects.select_related("satellite"), pk=pk)
    data = analytics.period_metrics(m.satellite, m.start_time, m.window_end, 120)
    facts = f"Mission {m.code} '{m.name}' ({m.status}). Objective: {m.objective}\n" + analytics.metrics_as_text(m.satellite, m.code, data)
    text, source = assistant.summarize_text(facts, "Write a concise natural-language mission summary.")
    body = pdf.build_pdf(f"Mission report {m.code} - {m.name}", m.satellite, data, text, "AI provider (LLM)" if source == "llm" else "demo mode (rule-based, no external AI)", f"Objective: {m.objective}")
    log_activity(request.user, "REPORT_PDF", m.code, request)
    resp = HttpResponse(body, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{m.code}_report.pdf"'
    return resp


def _metrics_csv(request, sat, start, end, name):
    data = analytics.period_metrics(sat, start, end)
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{name}_metrics.csv"'
    w = csv.writer(resp)
    w.writerow(["section", "metric", "value"])
    w.writerow(["window", "satellite", sat.satellite_id])
    w.writerow(["window", "start_utc", start.isoformat()])
    w.writerow(["window", "end_utc", end.isoformat()])
    w.writerow(["window", "samples", data["samples"]])
    for section in ("power", "battery", "thermal", "comm", "health"):
        for k, v in data[section].items():
            w.writerow([section, k, v])
    w.writerow(["anomalies", "count", data["anomalies"]["count"]])
    for k, v in data["anomalies"]["by_subsystem"].items():
        w.writerow(["anomalies", k, v])
    w.writerow(["commands", "total", data["commands"]["total"]])
    w.writerow(["alerts", "critical", data["alerts"]["critical"]])
    w.writerow(["alerts", "warning", data["alerts"]["warning"]])
    w.writerow([])
    s = data["series"]
    w.writerow(["time_utc", "battery_pct", "temp_internal_c", "power_w", "solar_w", "signal_dbm"])
    for row in zip(s["labels"], s["battery_pct"], s["temp_internal"], s["power_w"], s["solar_w"], s["signal_dbm"]):
        w.writerow(row)
    log_activity(request.user, "REPORT_CSV", name, request)
    return resp


# ------------------------------------------------------------------ reports hub (daily / weekly / compare)
def _period(request):
    kind = request.GET.get("type", "daily")
    try:
        day = datetime.strptime(request.GET.get("date", ""), "%Y-%m-%d").date()
    except ValueError:
        day = datetime.now(timezone.utc).date()
    if kind == "weekly":
        start_d = day - timedelta(days=day.weekday())            # Monday
        start = datetime.combine(start_d, time.min, tzinfo=timezone.utc)
        end = min(start + timedelta(days=7), datetime.now(timezone.utc))
    else:
        kind = "daily"
        start = datetime.combine(day, time.min, tzinfo=timezone.utc)
        end = min(start + timedelta(days=1), datetime.now(timezone.utc))
    if end <= start:
        end = start + timedelta(hours=1)
    return kind, day, start, end


@capability_required("generate_reports")
def reports(request):
    sat = get_selected_satellite(request)
    if request.GET.get("satellite"):
        sat = get_object_or_404(Satellite, satellite_id=request.GET["satellite"])
    kind, day, start, end = _period(request)
    missions = Mission.objects.select_related("satellite").order_by("-start_time")
    return render(request, "missions/reports.html", {
        "sat": sat, "kind": kind, "day": day, "start": start, "end": end, "missions": missions,
        "ma": request.GET.get("a", ""), "mb": request.GET.get("b", "")})


@capability_required("generate_reports")
def api_report(request):
    sat = get_object_or_404(Satellite, satellite_id=request.GET.get("satellite", ""))
    _, _, start, end = _period(request)
    return JsonResponse({"ok": True, "simulated": True, "metrics": analytics.to_jsonable(analytics.period_metrics(sat, start, end))})


@capability_required("generate_reports")
def report_csv(request):
    sat = get_object_or_404(Satellite, satellite_id=request.GET.get("satellite", ""))
    kind, day, start, end = _period(request)
    return _metrics_csv(request, sat, start, end, f"{sat.satellite_id}_{kind}_{day}")


@capability_required("generate_reports")
def report_pdf(request):
    sat = get_object_or_404(Satellite, satellite_id=request.GET.get("satellite", ""))
    kind, day, start, end = _period(request)
    data = analytics.period_metrics(sat, start, end, 120)
    text, source = assistant.summarize_text(analytics.metrics_as_text(sat, f"{kind.title()} summary", data), "Write a concise summary of this reporting period.")
    body = pdf.build_pdf(f"{kind.title()} summary - {sat.satellite_id}", sat, data, text,
                         "AI provider (LLM)" if source == "llm" else "demo mode (rule-based, no external AI)")
    resp = HttpResponse(body, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{sat.satellite_id}_{kind}_{day}.pdf"'
    return resp


@capability_required("generate_reports")
def api_compare(request):
    ids = [request.GET.get("a"), request.GET.get("b")]
    if not all(i and i.isdigit() for i in ids):
        return JsonResponse({"ok": False, "error": "Choose two missions to compare."}, status=400)
    if ids[0] == ids[1]:
        return JsonResponse({"ok": False, "error": "Choose two different missions."}, status=400)
    out = []
    for i in ids:
        m = get_object_or_404(Mission.objects.select_related("satellite"), pk=int(i))
        d = analytics.period_metrics(m.satellite, m.start_time, m.window_end, 60)
        out.append({"code": m.code, "name": m.name, "satellite": m.satellite.satellite_id, "samples": d["samples"], "hours": d["hours"],
                    "avg_power_w": d["power"]["avg_w"], "min_battery_pct": d["battery"]["min_pct"], "avg_battery_pct": d["battery"]["avg_pct"],
                    "max_temp_c": d["thermal"]["max_internal"], "contact_pct": d["comm"]["contact_pct"], "avg_health": d["health"]["avg"],
                    "anomalies": d["anomalies"]["count"], "commands": d["commands"]["total"],
                    "critical_alerts": d["alerts"]["critical"], "warning_alerts": d["alerts"]["warning"]})
    return JsonResponse({"ok": True, "missions": out})
