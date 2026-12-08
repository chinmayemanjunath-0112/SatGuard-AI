"""Train / retrain the anomaly detection model.

  python manage.py train_anomaly_model                 # defaults: 48 h x 8 virtual satellites
  python manage.py train_anomaly_model --hours 96 --satellites 12 --seed 7

Writes ml_models/anomaly_model.joblib and ml_models/anomaly_metrics.json.
The running server picks up the new file automatically (checked by modification time).
"""
import json

from django.core.management.base import BaseCommand

from ai_engine import ml


class Command(BaseCommand):
    help = "Train the Isolation Forest anomaly detector on simulated telemetry."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=48, help="Simulated hours per virtual satellite.")
        parser.add_argument("--satellites", type=int, default=8, help="Number of virtual training satellites.")
        parser.add_argument("--seed", type=int, default=42)

    def handle(self, *args, **o):
        self.stdout.write("Generating simulated telemetry and training (about 10-30 seconds)...")
        b = ml.train(hours=o["hours"], n_sats=o["satellites"], seed=o["seed"])
        self.stdout.write(self.style.SUCCESS(f"Model v{b['version']} saved to {ml.model_path()}"))
        self.stdout.write(json.dumps(b["metrics"], indent=2))
