import os
import sys
import logging
from contextlib import asynccontextmanager

# Dynamically add backend/src to PYTHONPATH for local development imports
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from motor.motor_asyncio import AsyncIOMotorClient

from api.routes import api_router
from core.config import settings
from services.websocket_manager import manager
from core.firebase import init_firebase

# ---------------------------------------------------------------------------
# Logging — structured format suitable for Northflank log aggregation
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Firebase initialisation (non-fatal if credentials are absent)
# ---------------------------------------------------------------------------
# Rate limiting & Rate tracking engine (60 req/min per IP for public APIs)
# ---------------------------------------------------------------------------
import time
from collections import defaultdict

_rate_limit_store = defaultdict(list)
RATE_LIMIT_MAX_REQUESTS = 60
RATE_LIMIT_WINDOW_SECONDS = 60

async def check_rate_limit(ip: str) -> bool:
    now = time.time()
    timestamps = [t for t in _rate_limit_store[ip] if now - t < RATE_LIMIT_WINDOW_SECONDS]
    _rate_limit_store[ip] = timestamps
    if len(timestamps) >= RATE_LIMIT_MAX_REQUESTS:
        return False
    _rate_limit_store[ip].append(now)
    return True

@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup Health Check ────────────────────────────────────────────────
    app.mongodb_client = AsyncIOMotorClient(
        settings.effective_mongodb_url,
        maxPoolSize=50,
        minPoolSize=5,
        serverSelectionTimeoutMS=5000,
    )
    app.mongodb = app.mongodb_client[settings.DATABASE_NAME]
    
    # 1. MongoDB Health Audit
    try:
        await app.mongodb_client.admin.command("ping")
        logger.info("[STARTUP] MongoDB connection validated.")
    except Exception as exc:
        logger.error("[STARTUP] MongoDB connection failed.")

    # Scraping belongs to the dedicated worker, including local runs.
    init_firebase()
    yield
    # ── Shutdown ─────────────────────────────────────────────────────────────
    app.mongodb_client.close()
    logger.info("Disconnected from MongoDB")


# ---------------------------------------------------------------------------
# FastAPI application
# In production, Swagger/OpenAPI documentation endpoints are disabled
# ---------------------------------------------------------------------------
_is_prod = os.getenv("ENVIRONMENT", "development").lower() == "production"
_enable_docs = os.getenv("ENABLE_API_DOCS", "false" if _is_prod else "true").lower() in ("true", "1")

app = FastAPI(
    title="HarvestHub API",
    description="Backend API for HarvestHub agricultural price tracking",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _enable_docs else None,
    redoc_url="/redoc" if _enable_docs else None,
    openapi_url="/openapi.json" if _enable_docs else None,
)

import secrets
from fastapi.middleware.gzip import GZipMiddleware

app.add_middleware(GZipMiddleware, minimum_size=1000)

@app.middleware("http")
async def rate_limit_middleware(request, call_next):
    # Exempt internal scraper endpoints, health check endpoints, and requests with valid internal token
    if (
        request.url.path.startswith("/api/")
        and not request.url.path.startswith("/api/health")
        and not request.url.path.startswith("/api/internal")
    ):
        internal_token = request.headers.get("X-Internal-Token")
        internal_secret = settings.INTERNAL_API_SECRET
        if internal_secret and internal_token and secrets.compare_digest(internal_token, internal_secret):
            return await call_next(request)

        client_ip = request.client.host if request.client else "127.0.0.1"
        allowed = await check_rate_limit(client_ip)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too Many Requests. Rate limit exceeded (max 60 requests/minute)."},
            )
    return await call_next(request)


# ---------------------------------------------------------------------------
# CORS
# Restricted to configured or safe local origins. Never default to wildcard.
# ---------------------------------------------------------------------------
_raw_origins = os.getenv("ALLOWED_ORIGINS", "")
ALLOWED_ORIGINS: list[str] = [o.strip() for o in _raw_origins.split(",") if o.strip()]
if not ALLOWED_ORIGINS:
    ALLOWED_ORIGINS = [
        "http://localhost",
        "http://127.0.0.1",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Internal-Token", "X-Automation-Secret"],
)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------
app.include_router(api_router, prefix="/api")

# ---------------------------------------------------------------------------
# Health check — required by Northflank and any load balancer
# ---------------------------------------------------------------------------
@app.get("/health", tags=["ops"])
async def health_check():
    """Liveness probe used by Northflank / load balancers."""
    try:
        # Ping MongoDB to confirm the connection is still alive
        await app.mongodb_client.admin.command("ping")
        return JSONResponse({"status": "healthy", "db": "ok"})
    except Exception as exc:
        logger.error("Health check failed: %s", exc)
        return JSONResponse({"status": "unhealthy", "db": "error"}, status_code=503)

# ---------------------------------------------------------------------------
# WebSocket — real-time dashboard price updates
# ---------------------------------------------------------------------------
@app.websocket("/ws/prices")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()   # keep connection alive; data direction is server→client
    except WebSocketDisconnect:
        manager.disconnect(websocket)

# ---------------------------------------------------------------------------
# Web dashboard — served as local web server home page
# Serves index.html on root (/) and (/dashboard)
# ---------------------------------------------------------------------------
_local_dashboard = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "web_dashboard", "index.html")
)
DASHBOARD_PATH: str = _local_dashboard if os.path.exists(_local_dashboard) else "/app/web_dashboard/index.html"


@app.get("/", tags=["ui"])
@app.get("/dashboard", tags=["ui"])
async def serve_dashboard():
    """Serve the single-page web dashboard as the home page."""
    if not os.path.exists(DASHBOARD_PATH):
        return JSONResponse(
            {"detail": "Dashboard file not found. Check COPY in Dockerfile."},
            status_code=404,
        )
    return FileResponse(DASHBOARD_PATH)


@app.get("/market.js", include_in_schema=False)
async def market_script():
    return FileResponse(os.path.join(os.path.dirname(DASHBOARD_PATH), "market.js"),
                        media_type="text/javascript")
