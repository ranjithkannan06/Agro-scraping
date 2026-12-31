"""Public price queries use the main price service without sharing credentials."""
import datetime

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth.dependencies import allow_public
from app.services.market import lookup, market_get, public_record

router = APIRouter(prefix="/prices", tags=["Prices"], dependencies=[Depends(allow_public)])


@router.get("")
async def list_prices(
    commodity: str | None = None, district: str | None = None, market: str | None = None,
    date_from: datetime.date | None = None, date_to: datetime.date | None = None,
    cursor: int = Query(1, ge=1, le=10000000), limit: int = Query(50, ge=1, le=100),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Invalid date range.")
    page = await market_get("prices", commodity=commodity, district=district, city=market,
                            date_from=date_from, date_to=date_to, page=cursor, page_size=limit)
    items = [public_record(row) for row in page["data"]]
    more = page.get("has_more", cursor * limit < page["total"] if "total" in page else len(items) == limit)
    return {"items": items, "next_cursor": str(cursor + 1) if more else None}


@router.get("/commodities")
async def list_price_commodities():
    return {"items": (await market_get("commodities"))["data"]}


@router.get("/districts")
async def list_price_districts():
    return {"items": (await market_get("districts"))["data"]}


@router.get("/markets")
async def list_price_markets(district: str | None = None):
    return {"items": (await market_get("markets", district=district))["data"]}


@router.get("/lookup")
async def lookup_market_price(commodity: str, district: str, market: str, date: datetime.date):
    return await lookup(commodity, district, market, date)
