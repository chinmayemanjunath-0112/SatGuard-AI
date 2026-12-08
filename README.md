# SatGuard AI – AI-Powered Satellite Monitoring and Control System

A Django full-stack **simulated satellite ground-control station** (ECE academic project): live telemetry, 3D orbit view,
ML anomaly detection, an AI assistant, a command centre, alerts, missions/reports, ground-station and digital-twin modules.

> **Everything is simulated.** All satellites, orbits, telemetry, ground-station links and commands are generated inside this
> application. It never talks to a real spacecraft, and orbits are idealised Kepler models – **not** real tracking data.

| Layer | Technology |
|---|---|
| Frontend | Django templates, Bootstrap 5, Chart.js, Three.js, Bootstrap Icons, vanilla JS (all bundled locally in `static/vendor`, no CDN needed) |
| Backend | Python, Django 5.2 (views, models, forms, auth, middleware, management commands) |
| SQLite | users/profiles/roles, satellites + subsystem config, missions + assignments, commands, alerts, ground stations, activity logs, simulation clock |
| MongoDB (PyMongo) | `telemetry_data`, `anomaly_analysis`, `ai_conversations`, `simulation_events`, `communication_logs` |
| AI | scikit-learn Isolation Forest + calibrated z-score envelope; LLM assistant through a server-side client (Anthropic or OpenAI-compatible) with an honest, labelled demo fallback |

## 1. Quick start (Windows 11 + VS Code)

Prerequisites: **Python 3.11+** (tick "Add python.exe to PATH") and, for persistent data, **MongoDB Community** (or a free Atlas cluster).

```bat
setup.bat                      :: creates .venv, installs requirements, creates .env, runs migrations
.venv\Scripts\activate
python manage.py create_demo_users           :: prints a random password ONCE (or: --password YourPassword)
python manage.py seed_demo_data              :: 6 satellites, 4 ground stations, 5 missions, 24 h of telemetry
run.bat                        :: http://127.0.0.1:8000/
```

In VS Code: *File → Open Folder* → this folder, *Ctrl+Shift+P → Python: Select Interpreter → `.venv`*, then use the integrated terminal for the commands above.

### No MongoDB yet? One-command demo
```bat
.venv\Scripts\activate
python scripts\run_demo_inmemory.py --password Choose-A-Password
```
Uses an in-memory fake MongoDB (mongomock) and a temporary SQLite file, seeds everything and starts the server. **Data is not persistent.** Good for a quick demo or review.

### Demo accounts
`create_demo_users` creates `admin`, `operator`, `analyst`. **There is no hardcoded password.** The password is, in order: `--password`, env `DEMO_USER_PASSWORD`, or a random value printed once. Re-run with `--reset --password X` to change it. For a real admin: `python manage.py createsuperuser`.

| Role | Can do |
|---|---|
| Administrator | everything: users, satellites, stations, missions, commands, reports |
| Mission Operator | monitor, execute simulated commands, acknowledge/resolve alerts, control the simulation |
| Analyst | telemetry history, AI analysis/assistant, retrain model, reports & exports (no commands) |

Self-registration always creates an **Analyst**; only an administrator can change roles.

## 2. MongoDB setup
* **Local:** install MongoDB Community Server (as a Windows service). Default `MONGODB_URI=mongodb://127.0.0.1:27017` works as is. Collections and indexes are created automatically.
* **Atlas:** create a free cluster → *Database Access*: add a user → *Network Access*: allow your IP → *Connect → Drivers*: copy the `mongodb+srv://…` string into `.env` as `MONGODB_URI` (replace user/password with your own; never commit `.env`).
* If MongoDB is unreachable the app shows a clear 503 page (or JSON error for APIs) explaining how to fix it; it does not crash.

## 3. AI configuration
* **Anomaly model** (no key needed): trained on simulated telemetry. A trained model ships in `ml_models/`. Retrain with
  `python manage.py train_anomaly_model [--hours 48] [--satellites 8] [--seed 42]`, or press *Retrain model* on the AI page (Admin/Analyst).
* **Assistant LLM** (optional): put `LLM_API_KEY` (and optionally `LLM_PROVIDER=anthropic|openai`, `LLM_MODEL`, `LLM_BASE_URL`) in `.env`. The key is read only on the server and never sent to the browser. Without a key the assistant answers in **DEMO MODE** from stored data with a rule-based responder, and every reply is labelled `DEMO RESPONDER` or `LLM`. If a live call fails the reply is labelled demo and the reason is shown.

## 4. Simulation
The simulation advances while a browser is open (the page polls `POST /telemetry/api/tick/` every 3 s) or via the CLI:
```bat
python manage.py simulation status | start | stop
python manage.py simulation run --speed 60      :: keeps ticking in a terminal even with no browser open
```
Speed (1–200x), start/stop are also in the Satellite Monitoring page header (Admin/Operator). Fault scenarios can be injected on *Settings*.

## 5. Tests and verification
```bat
python manage.py test               :: 90 tests; uses an in-memory MongoDB automatically
python manage.py check
python scripts\e2e_smoke.py         :: requests every page/API as admin, operator and analyst
```

## 6. Project layout
```
config/         settings, urls          accounts/   auth, roles, profile, activity log
core/           mongo, orbital maths, RBAC, middleware      dashboard/  fleet overview, search
satellites/     satellite + subsystem models, settings      telemetry/  simulator, engine, store, CSV
orbit/          3D orbit API            ai_engine/  ML, health summary, LLM client, assistant
commands/       command catalogue + executor                alerts/     rules, dedupe/cooldown
missions/       missions, analytics, PDF/CSV                ground_station/  passes, link budget
digital_twin/   state builder           templates/ static/ (css, js, vendor)   ml_models/  scripts/  docs/
```
See `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `docs/FEATURES.md` (features, limitations, API keys) and `docs/TROUBLESHOOTING.md`.
