# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `'python' is not recognized` | Install Python 3.11+ and tick *Add python.exe to PATH*; reopen the terminal. |
| `pip install` fails (scikit-learn/numpy) | Use Python 3.11–3.13 64-bit; run `python -m pip install --upgrade pip`, then `setup.bat` again. |
| Page shows **"MongoDB is unavailable"** (503) | Start the MongoDB Windows service (`net start MongoDB`) or fix `MONGODB_URI` in `.env`; for Atlas allow your IP in *Network Access*. No MongoDB? use `python scripts\run_demo_inmemory.py`. |
| Login works but dashboard is empty | Run `python manage.py seed_demo_data` (needs MongoDB reachable). |
| Don't know the password | `python manage.py create_demo_users --reset --password NewPass-123` |
| Telemetry not moving | Simulation stopped (Satellite Monitoring → Start) or no page open; use `python manage.py simulation run`. |
| 3D globe is black / blank | Browser WebGL disabled or very old GPU driver; try Chrome/Edge, enable hardware acceleration. Reload with Ctrl+F5. |
| Assistant says **DEMO** | No `LLM_API_KEY` in `.env` (expected). Restart the server after editing `.env`. |
| Assistant toast "LLM unavailable…" | The provider call failed (bad key/model/network); reply is clearly labelled demo and the reason is shown. Check `LLM_PROVIDER`, `LLM_MODEL`. |
| `CSRF verification failed` | Open the site via `http://127.0.0.1:8000` (not another host); clear cookies; add host to `DJANGO_ALLOWED_HOSTS`. |
| `DisallowedHost` | Add the host name to `DJANGO_ALLOWED_HOSTS` in `.env`. |
| `no such table` | `python manage.py migrate`. |
| Port 8000 busy | `python manage.py runserver 8001`. |
| Anomaly model missing/corrupt | `python manage.py train_anomaly_model` (takes ~1 minute). |
| In-memory demo lost my data | By design (mongomock). Use real MongoDB for persistence. |
| Tests fail on a fresh machine | Run `pip install -r requirements.txt` inside the venv, then `python manage.py test`. |
