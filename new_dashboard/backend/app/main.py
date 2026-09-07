"""
HarvestHub New Dashboard — FastAPI Application Entry Point.
Segment 2: Database Foundation & Data Models.
"""
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config.settings import settings
from app.api import api_router
from app.database import init_db, close_db, check_db_health

# Configure structured logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("new_dashboard")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("Starting %s v%s on port %d...", settings.APP_NAME, settings.APP_VERSION, settings.PORT)
    # Initialize MongoDB connection and safe indexes non-destructively
    await init_db()
    yield
    # Safely close MongoDB connection pool
    await close_db()
    logger.info("Shutting down %s cleanly.", settings.APP_NAME)


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Standalone foundation for the new HarvestHub dual-sided dashboard.",
    lifespan=lifespan,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
)

# CORS middleware — restricted to configured local dev frontend origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# Register API Router (/api/v1)
app.include_router(api_router, prefix="/api")


@app.get("/health", tags=["Health"])
async def root_health():
    """Convenience top-level health probe."""
    db_health = await check_db_health()
    overall_status = "ok" if db_health.get("status") == "connected" else "degraded"
    return JSONResponse(
        content={
            "status": overall_status,
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "database": db_health,
        }
    )


@app.get("/", tags=["Root"])
async def root():
    """Root endpoint verifying API foundation."""
    return {
        "message": f"Welcome to {settings.APP_NAME}",
        "docs": "/docs" if settings.DEBUG else "Disabled",
        "health": "/health",
    }
