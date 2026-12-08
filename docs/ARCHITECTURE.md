# Architecture and design decisions

## 1. Big picture
```
Browser (Bootstrap + Chart.js + Three.js, vanilla JS)
   │  polling every 3 s: POST /telemetry/api/tick/  +  GET JSON endpoints
   ▼
Django (views → services → models)               ┌────────────── SQLite ───────────────┐
 ├─ telemetry.engine  ── advances the simulation ─▶ Satellite (sim state), Alert, Command, │
 │    simulator.py  (physics, pure Python)        │ Mission, GroundStation, Users, Logs   │
 ├─ ai_engine.ml  ── scores every sample ──────────┴──────────────────────────────────────┘
 ├─ alerts.engine ── rules + ML → deduped alerts      ┌────────────── MongoDB ───────────────┐
 ├─ commands.executor ── mutates Satellite state ────▶ telemetry_data, anomaly_analysis,       │
 └─ ai_engine.assistant ── facts → LLM / demo         │ ai_conversations, simulation_events,   │
                                                      │ communication_logs                     │
                                                      └────────────────────────────────────────┘
```
**Single source of truth:** the `Satellite` row holds the simulated state (mode, payload, power saving, fault scenario, battery SoC, temperatures).
The simulator reads it, commands change it, the digital twin and dashboard display it. That is why a command visibly changes telemetry and the twin.

**Why two databases?** Relational, low-volume, integrity-critical data (users, missions, commands, alerts) lives in SQLite with Django's ORM and migrations.
High-volume, append-only time series and logs (telemetry, ML results, chat, events) live in MongoDB, indexed by `(satellite_id, timestamp)`.

## 2. Simulation (`telemetry/simulator.py`)
Pure-Python, deterministic physics per satellite and time step:
Kepler circular/eccentric orbit → sub-point lat/lon → cylindrical Earth shadow (eclipse) → solar power ∝ sun factor → battery state of charge integrated from
generation − load → voltage from a cell curve → first-order thermal lag with eclipse/load heating → link budget (free-space path loss at 2.2 GHz, elevation-dependent) → attitude as small sinusoids.
Values are continuous (no random jumps). Operating modes (nominal/safe, payload, power saving) change the load. **Fault scenarios** (`POWER_FAULT`, `LOAD_SPIKE`, `THERMAL_FAULT`, `COMM_FAULT`, `ATTITUDE_FAULT`) ramp in over ~30 simulated minutes.
`telemetry/engine.py` ticks all non-offline satellites (lock + minimum interval so many browser tabs cannot over-advance the clock), writes to MongoDB, calls ML and alerts, and logs AOS/LOS events.

## 3. Orbit maths (`core/orbital.py`, mirrored in `static/js/orbit.js`)
Mean motion `n=√(μ/a³)`, argument of latitude from epoch phase, rotation by RAAN and inclination to ECI, GMST rotation to ECEF, geodetic sub-point, look angles (azimuth/elevation/range) for a station. Simplified: no J2, drag or perturbations. The 3D view receives orbital elements from `/orbit/api/state/` and propagates in the browser with the same formulas.

## 4. Machine learning (`ai_engine/ml.py`)
* Features per subsystem (POWER, THERMAL, COMM, ATTITUDE) derived from telemetry (e.g. battery rate, solar power vs eclipse, signal residual vs the expected link budget, station elevation).
* **Per-subsystem Isolation Forest** (StandardScaler + IsolationForest) **plus a calibrated z-score envelope** (statistics learned from normal data, separately for sunlit/eclipse). The envelope makes detection robust and gives **explanations** (which parameter deviates, in σ).
* `anomaly_score = 0.5 × max_k(ratio_k)` so **0.5 is the alert threshold**; score ≥ 0.5 ⇒ anomalous.
* Training data: simulated nominal operation across random hardware/orbit/mode combinations and injected faults (labels come from the *observable effect*, not just the scenario flag). Validation metrics are saved in `ml_models/anomaly_metrics.json`.
* **Honest limits:** metrics describe the simulator, not real spacecraft; the envelope contributes most of the detection power on these simulated faults.

## 5. Alerts (`alerts/engine.py`)
Threshold rules (voltage, charge, temperature, power draw, signal residual, attitude, link loss) + ML alert after ≥2 consecutive anomalous samples.
Dedupe key `<satellite>:<rule>`: a persistent problem updates one alert (occurrence counter, severity escalation) instead of creating a new one per poll. Auto-resolve after 3 clear samples; flapping within the cooldown reopens the same alert; manually resolved alerts stay quiet during the cooldown.

## 6. Assistant (`ai_engine/assistant.py`, `llm.py`)
1. Detect the satellite and intents in the question. 2. Retrieve facts from SQLite/MongoDB. 3. If an LLM key exists, send *context + question* to the provider (server-side only); otherwise build a rule-based answer from the same facts.
4. Save both messages to `ai_conversations` with `source = llm | demo`. The UI shows the tag; failures fall back to demo and say why.

## 7. Security model
* Django auth + CSRF on every POST (the JS sends `X-CSRFToken`); `@capability_required(...)` on every view/API (JSON 401/403 for `/api/`, 403 page otherwise); denied access is written to the activity log.
* Role → capability map in `core/permissions.py`; templates use `caps.*` only to hide controls, the server enforces.
* No secrets in code or scripts: `.env` (git-ignored); API keys are never rendered into pages (tested).
* Commands only mutate simulated state. There is no spacecraft or hardware interface in the code base.
* Production notes: set `DJANGO_DEBUG=False`, a strong `DJANGO_SECRET_KEY`, correct `DJANGO_ALLOWED_HOSTS`, serve behind HTTPS.

## 8. Frontend pattern
`static/js/base.js` exposes `SG` (fetch wrapper with CSRF, toasts, shared tick loop `SG.onTick`, chart helpers). Each page registers a tick listener and renders from JSON. Vendor libraries are bundled so the app works offline.
