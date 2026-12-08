# Features, limitations and external services

## Implemented and verified
Verification performed in the build environment (Python 3.13, Linux, Chrome headless): 90 automated tests, a request sweep of every page/API
as each role, and a real-browser pass (headless Chrome) over every page plus the main interactive flows (command confirm → execute → twin update, assistant chat, orbit 3D/2D, telemetry tiles).

| Module | What works |
|---|---|
| Auth & roles | registration (always Analyst), login/logout, password validation, password reset (e-mail printed to console by default), profile + edit, password change, 3 roles, admin user CRUD, activity log, denied-access logging |
| Dashboard | fleet counts, health, alerts, missions computed from the DB; satellite cards, live battery chart, health bars, recent anomalies/commands/activity, auto-refresh |
| Telemetry | all required parameters, correlated physics-based simulation, start/stop + speed, live tiles, history chart with parameter/time range, min/max/avg, CSV export, MongoDB storage + indexes |
| Orbit (Three.js) | rotating textured Earth, day/night lighting, orbit paths, satellite models, labels, selection panel (altitude, velocity, lat/lon, period…), play/pause, speed, follow, 2D ground track; clearly labelled simulated |
| AI health | per-subsystem Isolation Forest + z-score envelope, anomaly score/threshold chart, parameter attribution, history, subsystem counts, health summary + recommended steps, retrain button/CLI, metrics |
| Assistant | context retrieval from both DBs, chat with history/timestamps/loading/clear, LLM client (server-side), labelled demo fallback |
| Commands | all 11 commands, confirmation dialog, permission checks, state changes, SQLite audit, filters/search/pagination |
| Alerts | rule + ML alerts, dedupe, cooldown, escalation, auto-resolve, acknowledge/resolve, filters, badge + dropdown |
| Missions & reports | CRUD, assignments, per-mission analytics/charts, daily/weekly reports, comparison, CSV + PDF, AI/demo mission summary computed only from stored data |
| Ground station | station CRUD, az/el polar plot, 2D map + footprint, pass prediction, link status, windows, AOS/LOS logs |
| Digital twin | SVG satellite recoloured from live subsystem state, readings per subsystem, quick commands reflected in real time |

## Known limitations (read before a demo)
* **MongoDB:** the automated tests and demo runner use `mongomock`. A real MongoDB server was **not available in the build environment**, so the PyMongo code was exercised through mongomock and the unavailable-server path through a closed port. Please run once against your MongoDB (`MONGO_USE_MOCK=False`) and report problems.
* **LLM:** live calls to Anthropic/OpenAI were **not tested** (no key/network in the build environment). The request code, error fallback and labelling are unit-tested with mocks. First real call may need a `LLM_MODEL` adjustment.
* **Not tested on Windows 11 itself:** `setup.bat`/`run.bat` are written for Windows but were not executed there; Python code is OS-independent and was run on Linux.
* The simulation only advances while a page is open (browser polling) or `manage.py simulation run` is running.
* Orbits are idealised (no J2/drag); the ground-station link budget is a simplified model.
* ML metrics describe simulated data; the model is a teaching/demo tool, not flight-ready fault detection.
* Password-reset e-mails go to the server console unless SMTP is configured.
* Development server only; use a proper WSGI server + HTTPS for any real deployment.

## External services that need keys / accounts
| Service | Needed for | Required? |
|---|---|---|
| MongoDB (local server or Atlas) | persistent telemetry/analysis/chat/logs | Required for normal use (not for the in-memory demo) |
| LLM provider API key (`LLM_API_KEY`) – Anthropic or OpenAI-compatible | live answers/summaries in the assistant and reports | Optional; demo mode works without it |
| SMTP server | real password-reset e-mails | Optional |
