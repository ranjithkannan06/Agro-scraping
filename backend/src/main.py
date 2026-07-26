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
init_firebase()

# ---------------------------------------------------------------------------
# Lifespan — replaces deprecated @app.on_event("startup"/"shutdown")
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ─────────────────────────────────────────────────────────────
    app.mongodb_client = AsyncIOMotorClient(
        settings.effective_mongodb_url,
        maxPoolSize=50,        # sensible upper bound for a small deployment
        minPoolSize=5,
        serverSelectionTimeoutMS=5000,
    )
    app.mongodb = app.mongodb_client[settings.DATABASE_NAME]
    logger.info("Connected to MongoDB at %s / db=%s", settings.MONGODB_URL, settings.DATABASE_NAME)
    yield
    # ── Shutdown ─────────────────────────────────────────────────────────────
    app.mongodb_client.close()
    logger.info("Disconnected from MongoDB")


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------
app = FastAPI(
    title="HarvestHub API",
    description="Backend API for HarvestHub agricultural price tracking",
    version="1.0.0",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS
# allow_credentials=True with allow_origins=["*"] is rejected by browsers
# (CORS spec violation). For a public read API we simply drop credentials,
# which lets any origin read data without exposing cookies/auth headers.
# Restrict ALLOWED_ORIGINS via env var for stricter deployments.
# ---------------------------------------------------------------------------
_raw_origins = os.getenv("ALLOWED_ORIGINS", "")
ALLOWED_ORIGINS: list[str] = [o.strip() for o in _raw_origins.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,   # must be False when allow_origins contains "*"
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Internal-Token"],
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
# Web dashboard — served as a static file
# Looks for the file relative to the source tree first (local dev),
# then falls back to the Docker image path (/app/web_dashboard/index.html).
# ---------------------------------------------------------------------------
_local_dashboard = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "web_dashboard", "index.html")
)
DASHBOARD_PATH: str = _local_dashboard if os.path.exists(_local_dashboard) else "/app/web_dashboard/index.html"


@app.get("/dashboard", tags=["ui"])
async def serve_dashboard():
    """Serve the single-page web dashboard."""
    if not os.path.exists(DASHBOARD_PATH):
        return JSONResponse(
            {"detail": "Dashboard file not found. Check COPY in Dockerfile."},
            status_code=404,
        )
    return FileResponse(DASHBOARD_PATH)


@app.get("/", tags=["ops"])
async def root():
    return {"message": "HarvestHub API is running", "dashboard": "/dashboard", "health": "/health", "docs": "/docs"}
