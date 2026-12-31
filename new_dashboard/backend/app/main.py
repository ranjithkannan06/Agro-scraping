"""
HarvestHub New Dashboard — FastAPI Application Entry Point.
"""
import asyncio
import logging
from contextlib import suppress
from app.repositories import UserRepository
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import api_router
from app.auth.dependencies import allow_public
from app.config.settings import settings
from app.database import check_db_health, close_db, init_db
from app.middleware.csrf import CSRFMiddleware
from app.routes import (
    admin_router,
    admin_users_router,
    auth_router,
    prices_router,
    profile_router,
    sales_router,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("new_dashboard")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("Starting %s v%s on port %d...", settings.APP_NAME, settings.APP_VERSION, settings.PORT)
    db = await init_db()

    async def expire_accounts():
        while True:
            try:
                await UserRepository(db["users"]).expire_pending()
            except Exception:
                logger.exception("Failed to expire pending account deletions")
            await asyncio.sleep(60)

    worker = asyncio.create_task(expire_accounts()) if db is not None else None
    try:
        yield
    finally:
        if worker:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
        await close_db()
    logger.info("Shutting down %s cleanly.", settings.APP_NAME)


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="HarvestHub customer and admin dashboard with read-only market pricing.",
    lifespan=lifespan,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
)

# Double-submit CSRF middleware (innermost before CORS wraps responses)
app.add_middleware(CSRFMiddleware)

# CORS middleware — restricted to configured frontend origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Client"],
)

@app.middleware("http")
async def prevent_private_caching(request, call_next):
    response = await call_next(request)
    if request.url.path.split("/")[1] in {"me", "admin", "auth"}:
        response.headers["Cache-Control"] = "no-store"
    return response


# Register application routers
app.include_router(api_router, prefix="/api")
app.include_router(auth_router, prefix="/auth", tags=["Auth"])
app.include_router(admin_users_router, prefix="/admin", tags=["Admin Users"])
app.include_router(admin_router, prefix="/admin", tags=["Admin"])
app.include_router(profile_router)
app.include_router(prices_router)
app.include_router(sales_router)


@app.get("/health", tags=["Health"], dependencies=[Depends(allow_public)])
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


@app.get("/", tags=["Root"], dependencies=[Depends(allow_public)])
async def root():
    """Root endpoint verifying API foundation."""
    return {
        "message": f"Welcome to {settings.APP_NAME}",
        "docs": "/docs" if settings.DEBUG else "Disabled",
        "health": "/health",
    }
