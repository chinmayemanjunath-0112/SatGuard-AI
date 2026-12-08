"""Create demo users, ground stations, satellites, 24 h of telemetry, missions and commands.

  python manage.py seed_demo_data                # add demo data (safe to re-run for users/stations/satellites)
  python manage.py seed_demo_data --flush        # wipe SQLite domain tables + MongoDB collections first (recommended for a clean start)
  python manage.py seed_demo_data --hours 48 --retrain --password "YourDemoPass123"

Requires MongoDB (or MONGO_USE_MOCK=1 for a throw-away in-memory demo).
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from core import mongo
from telemetry import seed


class Command(BaseCommand):
    help = "Seed the database with demo users, satellites, history and missions."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=float, default=24.0, help="Hours of telemetry history to simulate.")
        parser.add_argument("--flush", action="store_true", help="Delete existing satellites/missions/alerts/commands and Mongo data first.")
        parser.add_argument("--retrain", action="store_true", help="Retrain the anomaly model before seeding.")
        parser.add_argument("--password", help="Password for the demo users (default: $DEMO_USER_PASSWORD or random, printed once).")

    def handle(self, *args, **o):
        try:
            mongo.get_db()
        except mongo.MongoUnavailable as exc:
            raise CommandError(
                "MongoDB is not reachable.\n"
                f"  Reason: {exc.detail}\n"
                "  Start MongoDB (see README: 'MongoDB setup') or set MONGODB_URI in .env to your Atlas / local URI.") from exc
        opts = {"password": o["password"]} if o["password"] else {}
        call_command("create_demo_users", stdout=self.stdout, **opts)
        seed.seed(hours=o["hours"], do_flush=o["flush"], retrain=o["retrain"], log=self.stdout.write)
        self.stdout.write(self.style.SUCCESS("Demo data ready. Run: python manage.py runserver"))
