"""One-command demo WITHOUT MongoDB: uses an in-memory fake MongoDB (mongomock), a temporary SQLite file,
seeds sample data, and starts the server.  Data is NOT persistent - for demonstrations only.

    python scripts/run_demo_inmemory.py [--password SECRET] [--port 8000]
The demo users are admin / operator / analyst; the password is the --password value (or a random one printed below).
"""
import argparse, os, secrets, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ap = argparse.ArgumentParser(); ap.add_argument("--password"); ap.add_argument("--port", default="8000"); a = ap.parse_args()
pw = a.password or secrets.token_urlsafe(9)
os.environ["MONGO_USE_MOCK"] = "1"
os.environ.setdefault("SQLITE_PATH", os.path.join(tempfile.gettempdir(), "satguard_demo.sqlite3"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
if os.path.exists(os.environ["SQLITE_PATH"]): os.remove(os.environ["SQLITE_PATH"])

import django; django.setup()
from django.core.management import call_command
call_command("migrate", verbosity=0)
call_command("create_demo_users", password=pw, verbosity=0)
call_command("seed_demo_data", verbosity=0)
print("\n" + "=" * 62 + f"\n SatGuard AI demo (in-memory MongoDB)\n http://127.0.0.1:{a.port}/\n users: admin / operator / analyst   password: {pw}\n" + "=" * 62 + "\n")
# --noreload keeps the single process that owns the in-memory database
call_command("runserver", f"127.0.0.1:{a.port}", use_reloader=False)
