"""End-to-end smoke test: migrate + seed (in-memory Mongo) and request every page/API as each role.
Run:  MONGO_USE_MOCK=1 python scripts/e2e_smoke.py   (uses SQLITE_PATH if set; never touches your real DB when pointed at a temp file)"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("MONGO_USE_MOCK", "1")
import django, logging; django.setup(); logging.disable(logging.CRITICAL)
from django.core.management import call_command
from django.test import Client
from django.contrib.auth import get_user_model

call_command("migrate", verbosity=0)
call_command("create_demo_users", password="Demo-Pass-12345", verbosity=0)
call_command("seed_demo_data", verbosity=0)
from satellites.models import Satellite
from missions.models import Mission
from alerts.models import Alert
sat, mis = Satellite.objects.first(), Mission.objects.first()
al = Alert.objects.first()
sid = sat.satellite_id
GET = ["/", "/search/?q=sat", "/satellites/", f"/satellites/{sat.pk}/", "/satellites/settings/", "/telemetry/", f"/telemetry/api/latest/?satellite={sid}",
       f"/telemetry/api/history/?satellite={sid}&parameter=battery_pct&range=6h", f"/telemetry/api/stats/?satellite={sid}&parameter=battery_pct&range=6h",
       f"/telemetry/export.csv?satellite={sid}", "/dashboard/api/overview/", "/orbit/", "/orbit/api/state/", "/ai/", "/ai/assistant/", f"/ai/api/health/?satellite={sid}",
       "/ai/api/chat/history/", "/commands/", "/commands/api/history/", f"/commands/api/state/{sat.pk}/", "/alerts/", "/ground-station/", f"/ground-station/api/status/?satellite={sid}",
       "/ground-station/api/logs/", "/ground-station/stations/add/", "/digital-twin/", f"/digital-twin/api/state/?satellite={sid}", "/missions/", "/missions/add/",
       "/missions/reports/", f"/missions/reports/api/?satellite={sid}", f"/missions/reports/export.csv?satellite={sid}", f"/missions/reports/export.pdf?satellite={sid}",
       f"/missions/{mis.pk}/", f"/missions/{mis.pk}/edit/", f"/missions/{mis.pk}/api/metrics/", f"/missions/{mis.pk}/api/summary/", f"/missions/{mis.pk}/export.csv",
       f"/missions/{mis.pk}/export.pdf", "/profile/", "/users/", "/users/activity/"]
if al: GET += [f"/alerts/{al.pk}/"]
ids = list(Mission.objects.values_list("pk", flat=True))[:2]
if len(ids) == 2: GET.append(f"/missions/reports/compare/?a={ids[0]}&b={ids[1]}")
fails = 0
for user in ("admin", "operator", "analyst"):
    c = Client(HTTP_HOST="127.0.0.1"); ok = c.login(username=user, password="Demo-Pass-12345")
    if not ok:
        print("LOGIN FAILED", user); fails += 1; continue
    for u in GET:
        r = c.get(u)
        # 200 expected for admin; other roles may legitimately get 403 on some pages
        bad = r.status_code >= 500 or (user == "admin" and r.status_code != 200)
        if bad: fails += 1; print(f"[{user}] {r.status_code} {u}")
    if user == "admin":
        r = c.post("/telemetry/api/tick/"); print("tick", r.status_code)
        r = c.post("/ai/api/chat/", {"message": "What is the health of " + sid + "?"}); print("chat", r.status_code, r.json().get("source"))
# permission matrix spot checks
for user, url, want in [("analyst", "/users/", 403), ("operator", "/users/", 403), ("analyst", "/missions/add/", 403), ("analyst", "/ground-station/stations/add/", 403)]:
    c = Client(HTTP_HOST="127.0.0.1"); c.login(username=user, password="Demo-Pass-12345"); got = c.get(url).status_code
    if got != want: fails += 1; print(f"[PERM] {user} {url}: expected {want}, got {got}")
c = Client(HTTP_HOST="127.0.0.1"); c.login(username="analyst", password="Demo-Pass-12345")
r = c.post("/commands/api/execute/", {"satellite": sat.pk, "command": "REBOOT"}); print("analyst command ->", r.status_code)
if r.status_code != 403: fails += 1
r = Client(HTTP_HOST="127.0.0.1").get("/"); print("anon / ->", r.status_code)
if r.status_code != 302: fails += 1
print("FAILURES:", fails)
