"""
Public Market Price Repository (collection: market_prices).

Strictly READ-ONLY:
- Exposes zero write, insert, update, delete, replace, upsert, or drop methods.
- All queries use explicit MARKET_PRICE_PUBLIC_PROJECTION.
- Serves lookups backed by index (commodity_name, district, market_name, date_scraped desc).
"""
from typing import Dict, List, Optional

from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo import DESCENDING

from app.schemas.common import from_mongo_doc
from app.schemas.market_price import (
    MARKET_PRICE_PUBLIC_PROJECTION,
    MarketPricePublicResponse,
)


class PublicPriceRepository:
    """Read-only repository for public scraped market prices."""

    def __init__(self, collection: AsyncIOMotorCollection) -> None:
        if collection is None:
            raise ValueError("collection must not be None.")
        self._collection = collection

    async def get_latest_price(
        self,
        *,
        commodity_name: str,
        district: str,
        market_name: str,
    ) -> Optional[MarketPricePublicResponse]:
        query = {
            "commodity_name": commodity_name.strip(),
            "district": district.strip(),
            "market_name": market_name.strip(),
        }
        cursor = (
            self._collection.find(query, MARKET_PRICE_PUBLIC_PROJECTION)
            .sort([("date_scraped", DESCENDING)])
            .limit(1)
        )
        docs = await cursor.to_list(length=1)
        if not docs:
            return None
        return MarketPricePublicResponse.model_validate(from_mongo_doc(docs[0]))

    async def list_history(
        self,
        *,
        commodity_name: str,
        district: str,
        market_name: str,
        limit: int = 90,
    ) -> List[MarketPricePublicResponse]:
        if limit < 1 or limit > 500:
            raise ValueError("limit must be between 1 and 500.")
        query = {
            "commodity_name": commodity_name.strip(),
            "district": district.strip(),
            "market_name": market_name.strip(),
        }
        cursor = (
            self._collection.find(query, MARKET_PRICE_PUBLIC_PROJECTION)
            .sort([("date_scraped", DESCENDING)])
            .limit(limit)
        )
        docs = await cursor.to_list(length=limit)
        return [MarketPricePublicResponse.model_validate(from_mongo_doc(d)) for d in docs]

    async def list_prices(
        self,
        *,
        commodity_name: Optional[str] = None,
        district: Optional[str] = None,
        market_name: Optional[str] = None,
        limit: int = 100,
        skip: int = 0,
    ) -> List[MarketPricePublicResponse]:
        if limit < 1 or limit > 500:
            raise ValueError("limit must be between 1 and 500.")
        if skip < 0:
            raise ValueError("skip must be >= 0.")
        query: Dict[str, str] = {}
        if commodity_name is not None:
            query["commodity_name"] = commodity_name.strip()
        if district is not None:
            query["district"] = district.strip()
        if market_name is not None:
            query["market_name"] = market_name.strip()
        cursor = (
            self._collection.find(query, MARKET_PRICE_PUBLIC_PROJECTION)
            .sort([("date_scraped", DESCENDING)])
            .skip(skip)
            .limit(limit)
        )
        docs = await cursor.to_list(length=limit)
        return [MarketPricePublicResponse.model_validate(from_mongo_doc(d)) for d in docs]
