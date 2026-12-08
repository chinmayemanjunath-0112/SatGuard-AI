@echo off
REM SatGuard AI - start the development server (http://127.0.0.1:8000/)
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (
  echo [ERROR] Run setup.bat first.
  exit /b 1
)
call .venv\Scripts\activate.bat
python manage.py migrate --noinput
echo Starting SatGuard AI on http://127.0.0.1:8000/   (Ctrl+C to stop)
python manage.py runserver 127.0.0.1:8000
endlocal
