#!/usr/bin/env bash
# ==============================================================================
# 🌾 HarvestHub — WSL Linux Server Deployment & Management Script
# Designed for Ubuntu 24.04 LTS on WSL2
# ==============================================================================

set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

VENV_DIR="$PROJECT_DIR/.venv_wsl"
LOG_DIR="$PROJECT_DIR/scraper/output/logs"
PID_BACKEND="$PROJECT_DIR/.wsl_backend.pid"
PID_SCRAPER="$PROJECT_DIR/.wsl_scraper.pid"

mkdir -p "$LOG_DIR"

# Colors for terminal output
GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

print_banner() {
    echo -e "${GREEN}======================================================================${NC}"
    echo -e "${GREEN}🌾 HARVESTHUB — WSL LINUX SERVER MANAGER${NC}"
    echo -e "${GREEN}======================================================================${NC}"
}

setup_environment() {
    if [ ! -d "$VENV_DIR" ]; then
        echo -e "${YELLOW}Creating dedicated WSL virtual environment at $VENV_DIR...${NC}"
        python3 -m venv "$VENV_DIR"
        source "$VENV_DIR/bin/activate"
        echo -e "${CYAN}Installing Python dependencies (one-time setup)...${NC}"
        pip install --upgrade pip --quiet
        pip install -r requirements.txt --quiet
        pip install -r backend/requirements.txt --quiet
        pip install -r scraper/requirements.txt --quiet
        playwright install chromium
        echo -e "${GREEN}✓ Environment setup complete.${NC}"
    else
        source "$VENV_DIR/bin/activate"
    fi
}

force_setup() {
    print_banner
    echo -e "${YELLOW}Re-installing / updating all Python dependencies and Playwright in WSL...${NC}"
    if [ ! -d "$VENV_DIR" ]; then
        python3 -m venv "$VENV_DIR"
    fi
    source "$VENV_DIR/bin/activate"
    pip install --upgrade pip --quiet
    pip install -r requirements.txt --quiet
    pip install -r backend/requirements.txt --quiet
    pip install -r scraper/requirements.txt --quiet
    playwright install chromium
    echo -e "${GREEN}✓ Setup complete.${NC}"
}

check_mongodb() {
    echo -e "${CYAN}Auditing MongoDB connectivity from WSL...${NC}"
    source "$VENV_DIR/bin/activate"
    
    # Check if local or remote MongoDB is reachable
    python3 -c "
import os, sys
from pymongo import MongoClient
mongo_url = os.getenv('MONGODB_URL', 'mongodb://127.0.0.1:27017')
try:
    c = MongoClient(mongo_url, serverSelectionTimeoutMS=2000)
    c.admin.command('ping')
    print('OK')
except Exception as e:
    sys.exit(1)
" 2>/dev/null && DB_STATUS="OK" || DB_STATUS="FAIL"

    if [ "$DB_STATUS" = "OK" ]; then
        echo -e "${GREEN}✓ MongoDB connection verified.${NC}"
    else
        echo -e "${YELLOW}⚠ MongoDB is not responding on 127.0.0.1:27017 inside WSL.${NC}"
        echo -e "${YELLOW}  If using native WSL MongoDB, start it: sudo systemctl start mongod${NC}"
        echo -e "${YELLOW}  If using Windows MongoDB, ensure bindIp is 0.0.0.0 in Windows mongod.cfg${NC}"
    fi
}

start_services() {
    print_banner
    setup_environment
    check_mongodb

    BACKEND_PID=$(pgrep -f "uvicorn src.main:app" | head -n 1)
    SCRAPER_PID=$(pgrep -f "scraper/src/main.py" | head -n 1)

    if [ -n "$BACKEND_PID" ] && [ -n "$SCRAPER_PID" ]; then
        echo ""
        echo -e "${GREEN}✓ HarvestHub services are ALREADY RUNNING in WSL!${NC}"
        echo -e "  • Backend PID: ${CYAN}$BACKEND_PID${NC} (http://localhost:8000)"
        echo -e "  • Scraper PID: ${CYAN}$SCRAPER_PID${NC}"
        echo -e "  • To restart fresh: ${YELLOW}./wsl_server.sh stop && ./wsl_server.sh start${NC}"
        if [ -t 0 ]; then
            echo ""
            echo -e "${CYAN}📡 Streaming live data collection logs below (Press Ctrl+C anytime to detach):${NC}"
            echo -e "${GREEN}======================================================================${NC}"
            tail -n 25 -f "$LOG_DIR/wsl_scraper.log" 2>/dev/null || true
            echo ""
            echo -e "${GREEN}✓ Detached from log viewer. Services remain running in background.${NC}"
            echo -e "  • Check status:  ${CYAN}./wsl_server.sh status${NC}"
            echo -e "  • Re-view logs:  ${CYAN}./wsl_server.sh logs${NC}"
            echo -e "  • Stop services: ${CYAN}./wsl_server.sh stop${NC}"
        fi
        return
    fi

    echo ""
    echo -e "${GREEN}======================================================================${NC}"
    echo -e "${GREEN}🚀 STARTING HARVESTHUB SERVICES IN WSL...${NC}"
    echo -e "${GREEN}======================================================================${NC}"

    source "$VENV_DIR/bin/activate"

    # 1. Start Backend if not already running
    if [ -z "$BACKEND_PID" ]; then
        echo -e "${CYAN}Starting FastAPI Backend on port 8000...${NC}"
        export DISABLE_STARTUP_SCRAPE="true"
        nohup uvicorn src.main:app --app-dir backend --host 0.0.0.0 --port 8000 >> "$LOG_DIR/wsl_backend.log" 2>&1 &
        echo $! > "$PID_BACKEND"
        sleep 2
        if curl -s http://127.0.0.1:8000/health >/dev/null 2>&1; then
            echo -e "${GREEN}✓ Backend running & healthy on http://localhost:8000 (PID: $(cat "$PID_BACKEND")).${NC}"
        else
            echo -e "${GREEN}✓ Backend started (PID: $(cat "$PID_BACKEND")). Log: $LOG_DIR/wsl_backend.log${NC}"
        fi
    else
        echo -e "${GREEN}✓ Backend already running (PID: $BACKEND_PID).${NC}"
    fi

    # 2. Start Scraper Continuous Engine if not already running
    if [ -z "$SCRAPER_PID" ]; then
        echo -e "${CYAN}Starting Scraper Continuous Engine...${NC}"
        nohup python3 -u scraper/src/main.py >> "$LOG_DIR/wsl_scraper.log" 2>&1 &
        echo $! > "$PID_SCRAPER"
        echo -e "${GREEN}✓ Scraper service running (PID: $(cat "$PID_SCRAPER")). Log: $LOG_DIR/wsl_scraper.log${NC}"
    else
        echo -e "${GREEN}✓ Scraper already running (PID: $SCRAPER_PID).${NC}"
    fi

    # Detect IP
    LOCAL_IP=$(ip route get 1.1.1.1 2>/dev/null | awk '{print $7}' || hostname -I | awk '{print $1}')

    echo ""
    echo -e "${GREEN}======================================================================${NC}"
    echo -e "${GREEN}🌐 HARVESTHUB SERVER IS LIVE IN WSL!${NC}"
    echo -e "${GREEN}======================================================================${NC}"
    echo -e "  • Web Dashboard:                ${CYAN}http://localhost:8000${NC}"
    echo -e "  • Health Check:                 ${CYAN}http://localhost:8000/health${NC}"
    echo -e "  • API District Stats:           ${CYAN}http://localhost:8000/api/districts/stats${NC}"
    if [ -n "$LOCAL_IP" ]; then
    echo -e "  • Internal WSL IP:              ${CYAN}http://$LOCAL_IP:8000${NC}"
    fi
    echo -e "${GREEN}======================================================================${NC}"
    echo -e "To view backend logs:  tail -f $LOG_DIR/wsl_backend.log"
    echo -e "To view scraper logs:  tail -f $LOG_DIR/wsl_scraper.log"
    echo -e "To stop services:      ./wsl_server.sh stop"
    echo -e "${GREEN}======================================================================${NC}"
    if [ -t 0 ]; then
        echo ""
        echo -e "${CYAN}📡 Streaming live data collection logs below (Press Ctrl+C anytime to detach):${NC}"
        echo -e "${GREEN}======================================================================${NC}"
        tail -n 25 -f "$LOG_DIR/wsl_scraper.log" 2>/dev/null || true
        echo ""
        echo -e "${GREEN}✓ Detached from log viewer. Services remain running in background.${NC}"
        echo -e "  • Check status:  ${CYAN}./wsl_server.sh status${NC}"
        echo -e "  • Re-view logs:  ${CYAN}./wsl_server.sh logs${NC}"
        echo -e "  • Stop services: ${CYAN}./wsl_server.sh stop${NC}"
    else
        echo ""
        echo -e "${GREEN}✓ HarvestHub services started in background.${NC}"
        echo -e "  • Check status:  ./wsl_server.sh status"
        echo -e "  • Re-view logs:  ./wsl_server.sh logs"
        echo -e "  • Stop services: ./wsl_server.sh stop"
    fi
}

stop_services() {
    print_banner
    echo -e "${YELLOW}Stopping HarvestHub services in WSL...${NC}"

    if [ -f "$PID_BACKEND" ]; then
        PID=$(cat "$PID_BACKEND")
        if kill -0 "$PID" 2>/dev/null; then
            kill "$PID" && echo -e "${GREEN}✓ Backend stopped (PID: $PID)${NC}"
        fi
        rm -f "$PID_BACKEND"
    fi

    if [ -f "$PID_SCRAPER" ]; then
        PID=$(cat "$PID_SCRAPER")
        if kill -0 "$PID" 2>/dev/null; then
            kill "$PID" && echo -e "${GREEN}✓ Scraper stopped (PID: $PID)${NC}"
        fi
        rm -f "$PID_SCRAPER"
    fi

    # Fallback cleanup
    pkill -f "uvicorn src.main:app" 2>/dev/null || true
    pkill -f "python3 -u scraper/src/main.py" 2>/dev/null || true
    pkill -f "python3 scraper/src/main.py" 2>/dev/null || true
    sleep 1
    pkill -9 -f "scraper/src/main.py" 2>/dev/null || true
    pkill -9 -f "uvicorn src.main:app" 2>/dev/null || true
    rm -f "$PROJECT_DIR/.scraper.pid"
    rm -f "$PID_BACKEND" "$PID_SCRAPER"

    echo -e "${GREEN}All HarvestHub services in WSL stopped cleanly.${NC}"

}

status_services() {
    print_banner
    echo -e "${CYAN}Service Status in WSL:${NC}"
    BACKEND_PID=$(pgrep -f "uvicorn src.main:app" | head -n 1)
    SCRAPER_PID=$(pgrep -f "scraper/src/main.py" | head -n 1)

    if [ -n "$BACKEND_PID" ]; then
        echo -e "  • Backend: ${GREEN}RUNNING${NC} (PID: $BACKEND_PID)"
        if curl -s http://127.0.0.1:8000/health >/dev/null 2>&1; then
            echo -e "    - Health: ${GREEN}OK${NC} (http://localhost:8000)"
        else
            echo -e "    - Health: ${YELLOW}Starting up...${NC}"
        fi
    else
        echo -e "  • Backend: ${RED}STOPPED${NC}"
    fi

    if [ -n "$SCRAPER_PID" ]; then
        echo -e "  • Scraper: ${GREEN}RUNNING${NC} (PID: $SCRAPER_PID)"
    else
        echo -e "  • Scraper: ${RED}STOPPED${NC}"
    fi


    source "$VENV_DIR/bin/activate" 2>/dev/null || true
    python3 -c "
from pymongo import MongoClient
try:
    c = MongoClient('mongodb://127.0.0.1:27017', serverSelectionTimeoutMS=1000)
    cnt = c['harvesthub']['market_prices'].count_documents({})
    latest = c['harvesthub']['market_prices'].find_one(sort=[('date_scraped', -1)])
    d = latest.get('date_scraped') if latest else 'N/A'
    print(f'  • Database: \033[0;32m{cnt:,} records\033[0m (Latest date: {d})')
except Exception:
    pass
" 2>/dev/null || true
}

stream_logs() {
    echo -e "${CYAN}📡 Streaming live scraper logs (Press Ctrl+C to detach):${NC}"
    tail -n 30 -f "$LOG_DIR/wsl_scraper.log" 2>/dev/null
}

case "$1" in
    start)
        start_services
        ;;
    stop)
        stop_services
        ;;
    status)
        status_services
        ;;
    logs)
        stream_logs
        ;;
    setup)
        force_setup
        ;;
    *)
        start_services
        ;;
esac
