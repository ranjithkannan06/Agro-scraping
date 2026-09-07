@echo off
setlocal
echo ========================================================================
echo 🌾 HARVESTHUB NEW DASHBOARD — BACKEND LAUNCHER (PORT 8001)
echo ========================================================================

cd /d "%~dp0..\backend"

if not exist ".venv" (
    echo [INFO] Creating isolated Python virtual environment at .venv...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo [INFO] Verifying backend dependencies...
pip install -r requirements.txt --quiet

echo [INFO] Starting FastAPI New Dashboard backend on http://127.0.0.1:8001...
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
