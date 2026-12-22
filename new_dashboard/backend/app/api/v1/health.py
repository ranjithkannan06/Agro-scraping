"""
Health probe endpoint for the new dashboard backend.
Never exposes environment variables, credentials, or internal file paths.
Reports service status and safe MongoDB connectivity.
"""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.dependencies import allow_public
from app.config.settings import settings
from app.database import check_db_health

router = APIRouter()


class DatabaseHealth(BaseModel):
    status: str
    database: str
    latency_ms: Optional[float] = None
    error: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    database: DatabaseHealth


@router.get("/health", response_model=HealthResponse, summary="Service health probe", dependencies=[Depends(allow_public)])
async def get_health():
    """Returns safe liveness and database status without leaking secrets or system internals."""
    db_health = await check_db_health()
    overall_status = "ok" if db_health.get("status") == "connected" else "degraded"
    return HealthResponse(
        status=overall_status,
        app=settings.APP_NAME,
        version=settings.APP_VERSION,
        database=DatabaseHealth(**db_health),
    )
