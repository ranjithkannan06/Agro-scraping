"""Read-only HTTP adapter to the original HarvestHub market API."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from uuid import NAMESPACE_URL, uuid5

import httpx
from fastapi import HTTPException

from app.config.settings import settings


async def market_get(resource, **params):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{settings.MARKET_API_URL.rstrip('/')}/{resource}",
                params={k: v for k, v in params.items() if v is not None},
            )
            response.raise_for_status()
            payload = response.json()
            if (not isinstance(payload, dict) or payload.get("status") == "error"
                    or not isinstance(payload.get("data"), list)):
                raise ValueError("Unexpected market API response")
            return payload
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "Market price service unavailable.") from exc


def public_record(row):
    keys = ("commodity_name", "district", "market_name", "category", "variety",
            "date_scraped", "unit", "scraped_at", "source_url")
    record = {k: row.get(k) for k in keys}
    record["id"] = str(uuid5(NAMESPACE_URL, repr([record[k] for k in keys[:7]])))
    for key in ("price", "price_min", "price_max", "price_modal"):
        if row.get(key) is not None:
            record[key] = str(row[key])
    return record


async def lookup(commodity: str, district: str, market: str, target: date):
    start = target - timedelta(days=settings.PRICE_LOOKBACK_DAYS)
    payload = await market_get("prices", commodity=commodity, district=district, city=market,
                               exact=True, date_from=start, date_to=target, page_size=2)
    rows = payload["data"]
    if not rows:
        raise HTTPException(404, "No price in the requested lookback period.")
    row = rows[0]
    if len(rows) > 1 and rows[1]["date_scraped"] == row["date_scraped"]:
        raise HTTPException(409, "Several quotes match. Enter a manual price for this variety.")
    try:
        actual = date.fromisoformat(row["date_scraped"])
        values = (row["commodity_name"], row["district"], row["market_name"])
        if not start <= actual <= target or any(
            a.strip().casefold() != b.strip().casefold()
            for a, b in zip(values, (commodity, district, market))
        ):
            raise ValueError
        price = Decimal(str(row["price"]))
        if not price.is_finite() or price <= 0:
            raise ValueError
        raw = row["unit"].strip().lower()
    except (ValueError, KeyError, TypeError, AttributeError, InvalidOperation) as exc:
        raise HTTPException(502, "Invalid market price response.") from exc
    unit = {"ton": "tonne", "no's": "piece", "nos": "piece"}.get(raw, raw)
    if unit not in {"kg", "quintal", "tonne", "piece"}:
        raise HTTPException(422, "Unsupported benchmark unit. Use a manual price.")
    return dict(price=str(price), price_unit=unit, price_source_date=actual.isoformat(),
                fallback_used=actual != target, basis="exact" if actual == target else "previous")
