"""Control the simulation from the command line.

  python manage.py simulation status
  python manage.py simulation start [--speed 20]
  python manage.py simulation stop
  python manage.py simulation run  [--interval 2] [--speed 20]   # headless: keeps ticking until Ctrl+C
"""
import time

from django.core.management.base import BaseCommand, CommandError

from telemetry import engine
from telemetry.models import SimulationState


class Command(BaseCommand):
    help = "Start / stop / inspect / run the satellite simulation."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["status", "start", "stop", "run"])
        parser.add_argument("--speed", type=float, help="Simulation speed multiplier (1-200).")
        parser.add_argument("--interval", type=float, default=2.0, help="Seconds between ticks for 'run'.")

    def handle(self, *args, **o):
        state = SimulationState.load()
        if o["speed"] is not None:
            if not 1 <= o["speed"] <= 200:
                raise CommandError("--speed must be between 1 and 200")
            state.speed = o["speed"]
        if o["action"] == "start":
            state.is_running, state.last_real_tick = True, None
        elif o["action"] == "stop":
            state.is_running = False
        state.save()
        if o["action"] in ("status", "start", "stop"):
            self.stdout.write(f"running={state.is_running} speed={state.speed}x sim_clock={state.sim_clock:%Y-%m-%d %H:%M:%S}Z")
            return
        state.is_running, state.last_real_tick = True, None
        state.save()
        self.stdout.write(f"Running simulation at {state.speed}x, tick every {o['interval']}s. Ctrl+C to stop.")
        try:
            while True:
                s = engine.tick()
                self.stdout.write(f"tick: samples={s['samples']} sim_clock={s['sim_clock']}")
                time.sleep(o["interval"])
        except KeyboardInterrupt:
            self.stdout.write("Stopped.")
