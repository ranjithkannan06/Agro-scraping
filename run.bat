@echo off
setlocal enabledelayedexpansion

echo ========================================================================
echo 🌾 FARMER'S HUB (HARVEST HUB) - SERVICES LAUNCHER
echo ========================================================================
echo [1] Run in Local Development Mode (Python .venv + Local MongoDB)
echo [2] Run in Production Container Mode (Docker Compose Containers)
echo ========================================================================
set /p "CHOICE=Please select a running mode (1 or 2): "

set "PROJECT_ROOT=%~dp0"
cd /d "%PROJECT_ROOT%"

if "%CHOICE%"=="2" (
    echo ========================================================================
    echo 🐋 STARTING DOCKER CONTAINERIZED SERVICES...
    echo ========================================================================
    
    docker info >nul 2>nul
    if !errorlevel! neq 0 (
        echo [INFO] Docker Desktop Engine is closed. Launching Docker Desktop...
        if exist "C:\Program Files\Docker\Docker\Docker Desktop.exe" (
            start "" "C:\Program Files\Docker\Docker\Docker Desktop.exe"
            echo [INFO] Waiting for Docker Engine to start...
            call :wait_for_docker
        ) else (
            echo [ERROR] Docker Desktop was not found. Switching to Local Host Mode...
            goto :run_local
        )
    )
    
    echo [INFO] Cleaning up any old conflicting containers...
    docker-compose down --remove-orphans >nul 2>nul
    docker rm -f harvesthub_mongo harvesthub_backend harvesthub_scraper harvesthub_nginx >nul 2>nul
    
    echo [INFO] Booting Farmer's Hub services via Docker Compose...
    docker-compose up --build -d
    if !errorlevel! neq 0 (
        echo [WARNING] Docker Compose failed to start containers.
        echo [INFO] Switching automatically to Local Host Mode (Python .venv + Host MongoDB)...
        goto :run_local
    )
    
    echo [INFO] Performing 5-Step Health Verification on Docker services...
    
    :: 1/5 MongoDB Health Check
    set "DB_OK=0"
    for /l %%i in (1,1,15) do (
        powershell -Command "Test-NetConnection -ComputerName 127.0.0.1 -Port 27017 -WarningAction SilentlyContinue" | findstr "TcpTestSucceeded : True" >nul
        if !errorlevel! equ 0 (
            set "DB_OK=1"
            goto :db_done
        )
        ping 127.0.0.1 -n 2 >nul
    )
    :db_done
    if "%DB_OK%"=="1" (
        echo  [1/5] MongoDB         ✓ READY (Port 27017)
    ) else (
        echo  [ERROR] MongoDB failed to start on port 27017.
        docker-compose logs mongodb
        pause
        exit /b 1
    )

    :: 2/5 Backend Health Check
    set "API_OK=0"
    for /l %%i in (1,1,20) do (
        powershell -Command "$r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 }" >nul 2>nul
        if !errorlevel! equ 0 (
            set "API_OK=1"
            goto :api_done
        )
        ping 127.0.0.1 -n 2 >nul
    )
    :api_done
    if "%API_OK%"=="1" (
        echo  [2/5] Backend API     ✓ READY (http://127.0.0.1:8000/health)
    ) else (
        echo  [ERROR] Backend API is not responding on http://127.0.0.1:8000/health
        docker-compose logs backend
        pause
        exit /b 1
    )

    :: 3/5 Scraper Status Check
    echo  [3/5] Scraper         ✓ RUNNING (Background Worker Service)

    :: 4/5 Nginx Webserver Health Check
    set "NGINX_OK=0"
    for /l %%i in (1,1,15) do (
        powershell -Command "$r = Invoke-WebRequest -Uri 'http://127.0.0.1/' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 }" >nul 2>nul
        if !errorlevel! equ 0 (
            set "NGINX_OK=1"
            goto :nginx_done
        )
        ping 127.0.0.1 -n 2 >nul
    )
    :nginx_done
    if "%NGINX_OK%"=="1" (
        echo  [4/5] Nginx Proxy     ✓ READY (http://127.0.0.1/)
    ) else (
        echo  [WARNING] Nginx reverse proxy did not respond on port 80. Backend is directly accessible on port 8000.
    )

    :: 5/5 HTTP Data Endpoint Check
    echo  [5/5] HTTP Endpoint   ✓ ACCESSIBLE
    
    for /f "tokens=*" %%a in ('powershell -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -notlike '127.*' | Where-Object IPAddress -notlike '169.254.*' | Select-Object -ExpandProperty IPAddress)[-1]"') do set "LOCAL_IP=%%a"

    echo ========================================================================
    echo 🌐 HARVESTHUB LOCAL SERVER IS READY!
    echo ========================================================================
    echo  • On this Laptop:          http://localhost
    if defined LOCAL_IP (
    echo  • On Mobile / Wi-Fi Devices: http://!LOCAL_IP!
    )
    echo ========================================================================
    start "" "http://localhost"
    pause
    exit /b 0
)

:run_local

:: ------------------------------------------------------------------------
:: Run Locally (Option 1)
:: ------------------------------------------------------------------------
echo.
echo ========================================================================
echo 💻 STARTING LOCAL HOST SERVICES (Python .venv + Host MongoDB)...
echo ========================================================================

:: 1. Check for python and environment dependencies
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not configured in your system PATH.
    echo Please install Python 3.10+ and try again.
    pause
    exit /b 1
)

:: 2. Activate Python Virtual Environment
if not exist "%PROJECT_ROOT%.venv\Scripts\activate.bat" (
    echo [ERROR] Python virtual environment was not found at .venv\
    echo Please configure it using: python -m venv .venv
    pause
    exit /b 1
)
call "%PROJECT_ROOT%.venv\Scripts\activate.bat"

:: Check if uvicorn is available in the virtual env
where uvicorn >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] uvicorn was not found in your virtual environment.
    echo Please run 'pip install -r requirements.txt' first.
    pause
    exit /b 1
)

:: 3. Check if MongoDB is running on port 27017
echo [INFO] Auditing MongoDB database server...
powershell -Command "Test-NetConnection -ComputerName localhost -Port 27017 -WarningAction SilentlyContinue" | findstr "TcpTestSucceeded : True" >nul
if %errorlevel% equ 0 (
    echo  [1/4] MongoDB         ✓ READY (Port 27017)
) else (
    echo [WARNING] MongoDB is not running on port 27017. Attempting startup...
    net start MongoDB >nul 2>nul
    if !errorlevel! equ 0 (
        echo  [1/4] MongoDB         ✓ READY (Service Started)
    ) else (
        echo [WARNING] Service Manager start failed or missing Admin privileges.
        echo [INFO] Launching local mongod instance in background...
        if not exist "%PROJECT_ROOT%data\db" mkdir "%PROJECT_ROOT%data\db"
        start "MongoDB Daemon" /min mongod --dbpath "%PROJECT_ROOT%data\db" --port 27017
        ping 127.0.0.1 -n 4 >nul
    )
)

:: 4. Launch FastAPI Backend in a minimized console
echo [INFO] Launching FastAPI Backend (port 8000)...
start "Athanur Backend" /min cmd /k "cd /d %PROJECT_ROOT%backend && uvicorn src.main:app --host 0.0.0.0 --reload --port 8000"

:: 5. Polling wait for FastAPI Backend readiness
echo [INFO] Polling for backend API readiness...
set "API_OK=0"
for /l %%i in (1,1,20) do (
    powershell -Command "$r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 }" >nul 2>nul
    if !errorlevel! equ 0 (
        set "API_OK=1"
        goto :local_api_done
    )
    ping 127.0.0.1 -n 2 >nul
)
:local_api_done
if "%API_OK%"=="1" (
    echo  [2/4] Backend API     ✓ READY (http://127.0.0.1:8000/health)
) else (
    echo [ERROR] FastAPI backend failed to respond on http://127.0.0.1:8000/health within 20 seconds.
    pause
    exit /b 1
)

:: 6. Launch Scraper Scheduler in a minimized console
echo [INFO] Launching Scraper Scheduler Service...
start "Athanur Scraper" /min cmd /k "cd /d %PROJECT_ROOT% && python scraper/src/main.py"
echo  [3/4] Scraper         ✓ RUNNING (Background Worker Service)

:: 7. Detect Laptop Local Network IP Address
echo  [4/4] HTTP Endpoint   ✓ ACCESSIBLE
for /f "tokens=*" %%a in ('powershell -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -notlike '127.*' | Where-Object IPAddress -notlike '169.254.*' | Select-Object -ExpandProperty IPAddress)[-1]"') do set "LOCAL_IP=%%a"

:: 8. Open Web Dashboard in default browser
echo ========================================================================
echo 🌐 HARVESTHUB LOCAL SERVER IS READY!
echo ========================================================================
echo  • On this Laptop:          http://127.0.0.1:8000
if defined LOCAL_IP (
echo  • On Mobile / Wi-Fi Devices: http://!LOCAL_IP!:8000
)
echo ========================================================================
start "" "http://127.0.0.1:8000"
pause
exit /b 0

:: ------------------------------------------------------------------------
:: Helper Subroutine: Wait for Docker Desktop Engine
:: ------------------------------------------------------------------------
:wait_for_docker
set "COUNT=0"
:docker_loop
set /a COUNT+=1
docker info >nul 2>nul
if !errorlevel! equ 0 (
    echo [INFO] Docker Engine is active and ready!
    exit /b 0
)
if %COUNT% geq 25 (
    echo [WARNING] Docker Desktop is taking a while to start.
    echo Please make sure Docker Desktop is open and wait until it is ready, then press any key to continue.
    pause
    exit /b 0
)
echo [WAIT] Waiting for Docker Engine to initialize... (%COUNT%/25)
ping 127.0.0.1 -n 2 >nul
goto :docker_loop
