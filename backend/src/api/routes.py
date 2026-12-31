from fastapi import APIRouter, Request, HTTPException, Header, status, Query
from pydantic import BaseModel
from typing import Any, List, Optional
from datetime import date as date_obj, datetime
import logging
import os
import re
import secrets
from datetime import timezone, timedelta
from core.config import settings

IST = timezone(timedelta(hours=5, minutes=30))

logger = logging.getLogger(__name__)
api_router = APIRouter()

# ---------------------------------------------------------------------------
# Shared secret for internal service-to-service endpoints.
# Set INTERNAL_API_SECRET env var on both the backend and the scraper.
# ---------------------------------------------------------------------------
_INTERNAL_SECRET = settings.INTERNAL_API_SECRET.strip()


def _verify_internal_token(x_internal_token: Optional[str]) -> None:
    """Raise 403 if the caller does not supply the correct internal token."""
    if not _INTERNAL_SECRET:
        logger.error(
            "Access denied: INTERNAL_API_SECRET is not configured on the server."
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Internal authentication is not configured.",
        )
    if not x_internal_token or not secrets.compare_digest(x_internal_token, _INTERNAL_SECRET):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing internal authentication token.",
        )


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------
class TokenModel(BaseModel):
    token: str


class NotifyModel(BaseModel):
    items: List[Any]


# ---------------------------------------------------------------------------
# Device token registration
# ---------------------------------------------------------------------------
@api_router.post("/notifications/token", summary="Register FCM device token")
async def register_token(request: Request, data: TokenModel):
    try:
        db = request.app.mongodb
        collection = db["devices"]
        await collection.update_one(
            {"token": data.token},
            {"$set": {"token": data.token, "updated_at": datetime.utcnow()}},
            upsert=True,
        )
        return {"status": "success", "message": "Token registered"}
    except Exception as e:
        logger.error("Error registering device token: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to register device token. Please try again later.",
        )


# ---------------------------------------------------------------------------
# Internal — scraper → backend push notification hook
# ---------------------------------------------------------------------------
@api_router.post("/internal/notify", summary="[Internal] Trigger FCM push notifications")
async def trigger_notifications(
    request: Request,
    data: NotifyModel,
    x_internal_token: Optional[str] = Header(default=None),
):
    _verify_internal_token(x_internal_token)
    global _latest_cache
    _latest_cache["data"] = None  # Invalidate cache on new scraped records
    try:
        db = request.app.mongodb
        from services.notification_service import notify_price_changes
        await notify_price_changes(db, data.items)
        return {"status": "triggered"}
    except Exception as e:
        logger.error("Error sending FCM notifications: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Notification dispatch failed.",
        )


# ---------------------------------------------------------------------------
# Internal — scraper → dashboard WebSocket broadcast
# ---------------------------------------------------------------------------
@api_router.post("/internal/broadcast", summary="[Internal] Broadcast WebSocket update to dashboard")
async def trigger_broadcast(
    request: Request,
    data: NotifyModel,
    x_internal_token: Optional[str] = Header(default=None),
):
    """Called by the scraper after saving new data. Broadcasts to all connected dashboard clients."""
    _verify_internal_token(x_internal_token)
    global _latest_cache
    _latest_cache["data"] = None  # Invalidate cache on new scraped records
    try:
        from services.websocket_manager import manager
        await manager.broadcast_scraper_update(data.items)
        return {"status": "broadcasted", "count": len(data.items)}
    except Exception as e:
        logger.error("Error broadcasting websocket update: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Broadcast failed.",
        )


# ---------------------------------------------------------------------------
# Prices — paginated list with optional filters
# ---------------------------------------------------------------------------
@api_router.get("/prices", summary="Get paginated market prices")
async def get_prices(
    request: Request,
    category: Optional[str] = Query(None, description="Category filter"),
    district: Optional[str] = Query(None, description="District filter"),
    city: Optional[str] = Query(None, description="City/Market filter"),
    commodity: Optional[str] = Query(None, description="Commodity name filter"),
    date: Optional[str] = Query(None, description="Date filter (YYYY-MM-DD)"),
    date_from: Optional[date_obj] = None,
    date_to: Optional[date_obj] = None,
    exact: bool = False,
    variety: Optional[str] = None,
    unit: Optional[str] = None,
    latest_fallback: bool = Query(False, description="Fallback to latest available date if date has 0 records"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(100, ge=1, le=500, description="Records per page"),
):
    try:
        db = request.app.mongodb
        collection = db["market_prices"]

        if date_from and date_to and date_from > date_to:
            raise HTTPException(422, "Invalid date range")
        query = {}
        for field, value in (("commodity_name", commodity), ("category", category),
                             ("district", district), ("market_name", city),
                             ("variety", variety), ("unit", unit)):
            if value is None:
                continue
            pattern = re.escape(value.strip())
            if exact or field in ("category", "variety", "unit"):
                pattern = f"^{pattern}$"
            match = {"$regex": pattern, "$options": "i"}
            if (field, value) in (("variety", ""), ("unit", "Kg")):
                query.setdefault("$and", []).append({"$or": [{field: match}, {field: None}]})
            else:
                query[field] = match
        if date and (date_from or date_to):
            raise HTTPException(422, "Choose either a date or a range")
        effective = date
        if date:
            try:
                effective = date_obj.fromisoformat(date).isoformat()
            except ValueError:
                raise HTTPException(422, "Expected YYYY-MM-DD")
            if latest_fallback:
                latest = await collection.find_one(
                    {**query, "date_scraped": {"$lte": effective}},
                    {"date_scraped": 1}, sort=[("date_scraped", -1)])
                if latest:
                    effective = latest["date_scraped"]
            query["date_scraped"] = effective
        elif date_from or date_to:
            bounds = {}
            if date_from:
                bounds["$gte"] = date_from.isoformat()
            if date_to:
                bounds["$lte"] = date_to.isoformat()
            query["date_scraped"] = bounds
        total = await collection.count_documents(query)
        cursor = (collection.find(query, {"_id": 0})
                  .sort([("date_scraped", -1), ("_id", 1)])
                  .skip((page - 1) * page_size).limit(page_size))
        results = await cursor.to_list(length=page_size)
        return {
            "status": "success", "page": page, "page_size": page_size,
            "count": len(results), "total": total, "has_more": page * page_size < total,
            "effective_date": effective if total else None, "data": results,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error in get_prices: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Data retrieval failed.",
        )


# ---------------------------------------------------------------------------
# Latest prices — most recent record per (commodity, market) pair
# In-memory TTL cache: 60s TTL so new data appears rapidly
# ---------------------------------------------------------------------------
_latest_cache: dict = {"data": None, "expires_at": 0.0}
_LATEST_CACHE_TTL_SECONDS = 60  # 60 seconds (1 minute)


def latest_page(records, cached, page, page_size):
    start = (page - 1) * page_size
    data = records[start:start + page_size]
    return {"status": "success", "cached": cached, "data": data, "page": page,
            "count": len(data), "total": len(records), "page_size": page_size,
            "has_more": start + len(data) < len(records)}


@api_router.get("/prices/latest", summary="Latest price per commodity per market")
async def get_latest_prices(request: Request, refresh: bool = False, page: int = Query(1, ge=1),
                            page_size: int = Query(500, ge=1, le=500)):
    """
    Returns paginated latest quotes by commodity, market, district, variety and unit.
    Result is cached for 60 seconds or invalidated on force refresh / new data.
    """
    import time
    now = time.monotonic()
    if not refresh and _latest_cache["data"] is not None and now < _latest_cache["expires_at"]:
        return latest_page(_latest_cache["data"], True, page, page_size)

    try:
        db = request.app.mongodb
        collection = db["market_prices"]

        pipeline = [
            {"$sort": {"date_scraped": -1, "_id": 1}},
            {
                "$group": {
                    "_id": {
                        "commodity_name": "$commodity_name",
                        "market_name": "$market_name",
                        "district": "$district",
                        "variety": {"$ifNull": ["$variety", ""]},
                        "unit": {"$ifNull": ["$unit", "Kg"]},
                    },
                    "latest_record": {"$first": "$$ROOT"},
                }
            },
            {"$replaceRoot": {"newRoot": "$latest_record"}},
            {"$sort": {"date_scraped": -1, "_id": 1}},
            {"$project": {"_id": 0}},
        ]

        cursor = collection.aggregate(pipeline, allowDiskUse=True)
        results = await cursor.to_list(length=None)

        _latest_cache["data"] = results
        _latest_cache["expires_at"] = now + _LATEST_CACHE_TTL_SECONDS

        return latest_page(results, False, page, page_size)
    except Exception as e:
        logger.error("Error in get_latest_prices: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Data retrieval failed.",
        )


def _clean_district(name: str) -> str:
    if not name:
        return ""
    cleaned = " ".join(word.capitalize() for word in str(name).strip().split())
    return re.sub(r'(?i)\s+city$', '', cleaned).strip()


def _clean_market(name: str) -> str:
    if not name:
        return ""
    return " ".join(word.capitalize() for word in str(name).strip().split())



# ---------------------------------------------------------------------------
# Districts
# ---------------------------------------------------------------------------
@api_router.get("/districts", summary="List all known districts")
async def get_districts(request: Request):
    """Returns a unique sorted list of all districts in the database."""
    try:
        db = request.app.mongodb
        collection = db["market_prices"]
        districts = await collection.distinct("district")
        markets = await collection.distinct(
            "market_name", {"$or": [{"district": None}, {"district": ""}]}
        )
        combined = sorted({_clean_district(d) for d in districts if d} | {_clean_district(m) for m in markets if m})
        combined = [c for c in combined if c]
        return {"status": "success", "data": combined}
    except Exception as e:
        logger.error("Error fetching districts: %s", e)
        return {"status": "error", "data": []}


@api_router.get("/districts/stats", summary="Database coverage statistics")
async def get_districts_stats(request: Request):
    """Returns rich statistics about database coverage for the dashboard status card."""
    try:
        db = request.app.mongodb
        collection = db["market_prices"]

        total_records = await collection.count_documents({})
        districts = await collection.distinct("district")
        markets = await collection.distinct(
            "market_name", {"$or": [{"district": None}, {"district": ""}]}
        )
        combined = sorted({_clean_district(d) for d in districts if d} | {_clean_district(m) for m in markets if m})
        combined = [c for c in combined if c]


        latest_doc = await collection.find_one({}, sort=[("scraped_at", -1)])
        last_updated = (
            latest_doc["scraped_at"].isoformat()
            if latest_doc and "scraped_at" in latest_doc and hasattr(latest_doc["scraped_at"], "isoformat")
            else (str(latest_doc["scraped_at"]) if latest_doc and "scraped_at" in latest_doc else None)
        )

        return {
            "status": "Live" if total_records > 0 else "Empty",
            "count": len(combined),
            "districts": combined,
            "total_records": total_records,
            "last_updated": last_updated,
        }
    except Exception as e:
        logger.error("Error fetching district stats: %s", e)
        return {"count": 0, "districts": [], "status": "Error"}


@api_router.get("/districts/today", summary="Districts updated today")
async def get_districts_today(request: Request, date: Optional[str] = None):
    """Returns unique districts updated on a specific date (defaults to today)."""
    if not date:
        date = datetime.now(IST).date().isoformat()

    try:
        db = request.app.mongodb
        collection = db["market_prices"]
        districts = await collection.distinct("district", {"date_scraped": date})
        markets = await collection.distinct(
            "market_name",
            {"date_scraped": date, "$or": [{"district": None}, {"district": ""}]},
        )
        combined = sorted({d for d in districts if d} | {m for m in markets if m})
        return {"status": "success", "date": date, "count": len(combined), "data": combined}

    except Exception as e:
        logger.error("Error fetching today's districts: %s", e)
        return {"status": "error", "data": []}


# ---------------------------------------------------------------------------
# Markets
# ---------------------------------------------------------------------------
@api_router.get("/markets", summary="List markets for a district")
async def get_markets(request: Request, district: Optional[str] = None):
    """Returns a unique sorted list of markets, optionally filtered by district."""
    try:
        db = request.app.mongodb
        collection = db["market_prices"]
        if district:
            clean_d = _clean_district(district)
            d_base = re.sub(r'(?i)\s+city$', '', clean_d.strip())
            esc_base = re.escape(d_base)
            query = {"$or": [
                {"district": {"$regex": f"^{esc_base}(?: city)?$", "$options": "i"}},
                {"district": {"$in": [None, ""]},
                 "market_name": {"$regex": f"^{esc_base}(?: city)?$", "$options": "i"}}
            ]}
            markets = await collection.distinct("market_name", query)
            return {"status": "success", "data": sorted({_clean_market(m) for m in markets if m})}

        markets = await collection.distinct("market_name")
        markets = sorted({_clean_market(m) for m in markets if m})
        return {"status": "success", "data": markets}

    except Exception as e:
        logger.error("Error fetching markets: %s", e)
        return {"status": "error", "data": []}


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------

@api_router.get("/commodities")
async def get_commodities(request: Request):
    names = await request.app.mongodb["market_prices"].distinct("commodity_name")
    return {"status": "success", "data": sorted(name for name in names if name)}


@api_router.get("/categories", summary="List all commodity categories")
async def get_categories(request: Request):
    """Returns a unique sorted list of all commodity categories."""
    try:
        db = request.app.mongodb
        collection = db["market_prices"]
        categories = await collection.distinct("category")
        categories = sorted(c for c in categories if c)
        return {"status": "success", "data": categories}
    except Exception as e:
        logger.error("Error fetching categories: %s", e)
        return {"status": "error", "data": []}


# ---------------------------------------------------------------------------
# Scraper status
# ---------------------------------------------------------------------------
@api_router.get("/scraper/status", summary="Today's scraper run summary")
async def get_scraper_status(request: Request):
    try:
        db = request.app.mongodb
        collection = db["market_prices"]
        today = datetime.now(IST).date().isoformat()

        districts_today = await collection.distinct("district", {"date_scraped": today})
        total_today = await collection.count_documents({"date_scraped": today})

        latest_doc = await collection.find_one(
            {"date_scraped": today},
            sort=[("scraped_at", -1)],
        )
        last_updated = (
            latest_doc["scraped_at"].isoformat()
            if latest_doc and "scraped_at" in latest_doc and hasattr(latest_doc["scraped_at"], "isoformat")
            else (str(latest_doc["scraped_at"]) if latest_doc and "scraped_at" in latest_doc else None)
        )

        return {
            "status": "success",
            "date": today,
            "districts_count": len(districts_today),
            "districts": sorted(d for d in districts_today if d),
            "total_records": total_today,
            "last_updated": last_updated,
        }
    except Exception as e:
        logger.error("Error in get_scraper_status: %s", e)
        raise HTTPException(status_code=500, detail="Failed to retrieve scraper status.")


# ---------------------------------------------------------------------------
# Cities / Markets
# ---------------------------------------------------------------------------
@api_router.get("/cities", summary="List markets/cities (optionally filtered by district)")
async def get_cities(request: Request, district: Optional[str] = None):
    try:
        db = request.app.mongodb
        collection = db["market_prices"]
        query: dict = {}
        if district:
            esc_district = re.escape(district.strip())
            query["$or"] = [
                {"district": {"$regex": esc_district, "$options": "i"}},
                {"market_name": {"$regex": esc_district, "$options": "i"}},
            ]
        cities = await collection.distinct("market_name", query)
        if not cities:
            raise HTTPException(status_code=404, detail="No markets/cities found.")
        return {"status": "success", "data": sorted(cities)}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error fetching cities: %s", e)
        raise HTTPException(status_code=500, detail="Failed to retrieve market locations.")




@api_router.post("/sync/trigger", status_code=202, summary="Trigger authenticated ETL scraping & synchronization")
async def trigger_sync(request: Request):
    """
    Authenticated endpoint to trigger the ETL scraper & Google Sheets sync.
    Requires header: X-Automation-Secret or Authorization: Bearer <AUTOMATION_SECRET>.
    """
    auth_secret = os.getenv("AUTOMATION_SECRET")
    if not auth_secret:
        logger.error("Refusing sync trigger: AUTOMATION_SECRET is not configured.")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sync execution is disabled. AUTOMATION_SECRET is not configured.",
        )
    provided_secret = request.headers.get("X-Automation-Secret")
    if not provided_secret:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            provided_secret = auth_header[7:]

    if not provided_secret or provided_secret != auth_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized. Valid automation secret is required to execute sync.",
        )

    try:
        # A single durable pending request coalesces repeated clicks.
        await request.app.mongodb["scraper_requests"].update_one(
            {"_id": "manual"}, {"$set": {"requested_at": datetime.now(timezone.utc)}},
            upsert=True)
        return {"status": "queued"}
    except Exception as e:
        logger.error("Authenticated sync trigger failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Sync execution failed.",
        )


@api_router.get("/health/detailed", summary="Detailed health status audit across system components")
async def detailed_health_status(request: Request, x_internal_token: Optional[str] = Header(default=None)):
    """
    Internal diagnostic health endpoint. Requires internal token.
    """
    _verify_internal_token(x_internal_token)
    health_info = {
        "status": "healthy",
        "mongodb": "unknown",
        "total_records": 0,
        "districts_count": 0,
        "google_sheets_credentials": False,
        "scraper_pid_lock": False,
    }
    
    # 1. MongoDB Check
    try:
        db = request.app.mongodb
        collection = db["market_prices"]
        await request.app.mongodb_client.admin.command("ping")
        health_info["mongodb"] = "ok"
        health_info["total_records"] = await collection.count_documents({})
        districts = await collection.distinct("district")
        health_info["districts_count"] = len(districts)
    except Exception as exc:
        logger.error("Detailed health check MongoDB error: %s", exc)
        health_info["mongodb"] = "error"
        health_info["status"] = "degraded"

    # 2. Google Sheets Credential Check
    from core.firebase import SERVICE_ACCOUNT_PATH as creds_path
    health_info["google_sheets_credentials"] = os.path.exists(creds_path) and os.path.getsize(creds_path) > 0

    # 3. Scraper PID Lock Check
    pid_file = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".scraper.pid"))
    health_info["scraper_pid_lock"] = os.path.exists(pid_file)

    return health_info


