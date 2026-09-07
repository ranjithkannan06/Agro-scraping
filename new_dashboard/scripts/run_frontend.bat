@echo off
setlocal
echo ========================================================================
echo 🌾 HARVESTHUB NEW DASHBOARD — FRONTEND LAUNCHER (PORT 5173)
echo ========================================================================

cd /d "%~dp0..\frontend"

if not exist "node_modules" (
    echo [INFO] Installing frontend dependencies...
    call npm install
)

echo [INFO] Starting Vite development server on http://localhost:5173...
call npm run dev
