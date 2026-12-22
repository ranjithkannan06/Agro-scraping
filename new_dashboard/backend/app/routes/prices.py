"""
Public Market Prices Routes (Phase 3 Stub — 501).
"""
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.auth.dependencies import allow_public

router = APIRouter()


def _not_implemented() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        content={
            "error": {
                "code": "NOT_IMPLEMENTED",
                "message": "Prices endpoint is not implemented yet.",
            }
        },
    )


@router.get("/prices", tags=["Prices"], dependencies=[Depends(allow_public)])
async def list_prices():
    return _not_implemented()


@router.get("/prices/commodities", tags=["Prices"], dependencies=[Depends(allow_public)])
async def list_price_commodities():
    return _not_implemented()


@router.get("/prices/districts", tags=["Prices"], dependencies=[Depends(allow_public)])
async def list_price_districts():
    return _not_implemented()


@router.get("/prices/markets", tags=["Prices"], dependencies=[Depends(allow_public)])
async def list_price_markets():
    return _not_implemented()


@router.get("/prices/lookup", tags=["Prices"], dependencies=[Depends(allow_public)])
async def lookup_market_price():
    return _not_implemented()
