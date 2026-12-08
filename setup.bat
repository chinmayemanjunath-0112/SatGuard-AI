@echo off
REM SatGuard AI - Windows setup. Creates a virtual environment, installs packages, prepares .env, runs migrations.
REM Contains NO passwords or API keys.
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python was not found. Install Python 3.11+ from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  exit /b 1
)

if not exist .venv (
  echo [1/5] Creating virtual environment .venv ...
  python -m venv .venv || (echo [ERROR] Could not create the virtual environment. & exit /b 1)
) else (
  echo [1/5] Virtual environment already exists.
)

call .venv\Scripts\activate.bat
echo [2/5] Installing requirements ...
python -m pip install --upgrade pip >nul
pip install -r requirements.txt || (echo [ERROR] pip install failed. See docs\TROUBLESHOOTING.md & exit /b 1)

echo [3/5] Checking configuration ...
if not exist .env (
  copy .env.example .env >nul
  echo       Created .env from .env.example - open it and set DJANGO_SECRET_KEY, MONGODB_URI and optionally LLM_API_KEY.
)
python manage.py check || (echo [ERROR] Django configuration check failed. & exit /b 1)

echo [4/5] Running database migrations (SQLite) ...
python manage.py migrate || (echo [ERROR] Migration failed. & exit /b 1)

echo [5/5] Done.
echo.
echo ===================== NEXT STEPS =====================
echo  1. Start MongoDB (local service) or put an Atlas URI in .env.
echo     No MongoDB yet?  Run  python scripts\run_demo_inmemory.py  for a one-command demo (data is not persistent).
echo  2. Create the demo accounts (prints a random password once, or use --password):
echo        python manage.py create_demo_users
echo  3. Load sample satellites, stations, missions and 24 h of telemetry:
echo        python manage.py seed_demo_data
echo  4. Run the server:   run.bat     then open http://127.0.0.1:8000/
echo =======================================================
endlocal
