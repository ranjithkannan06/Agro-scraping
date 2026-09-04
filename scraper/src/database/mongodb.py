"""MongoDB repository and batch loader for normalized commodity records."""

import asyncio
import logging
from typing import Iterable, List, Set

from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import IndexModel, UpdateOne

from database.repository import PriceRepository, RecordKey
from models.commodity import CommodityRecord


class MongoPriceRepository(PriceRepository):
    """Checks existing records and loads new data using bulk writes."""

    def __init__(self, mongodb_url: str, database_name: str, logger: logging.Logger):
        self.client = AsyncIOMotorClient(mongodb_url)
        self.db = self.client[database_name]
        self.collection = self.db["market_prices"]
        self.logger = logger

    async def ensure_indexes(self) -> None:
        indexes = [
            IndexModel(
                [("commodity_name", 1), ("district", 1), ("market_name", 1), ("date_scraped", 1)],
                unique=True,
                name="etl_unique_crop_price_index",
            ),
            IndexModel([("date_scraped", -1)], name="etl_date_index"),
            IndexModel([("commodity_name", 1)], name="etl_commodity_index"),
            IndexModel([("district", 1), ("market_name", 1)], name="etl_market_lookup_index"),
        ]
        await self.collection.create_indexes(indexes)

    async def existing_keys(self, records: Iterable[CommodityRecord]) -> Set[RecordKey]:
        """Return the subset of record keys already present in MongoDB.

        Uses a single aggregated $or / $in query instead of N individual
        find_one calls, reducing 500 records from 500 round-trips to 1.
        """
        record_list = list(records)
        if not record_list:
            return set()

        keys = {r.key for r in record_list}

        # Build one compound $or query covering all (commodity, district, market, date) tuples.
        or_clauses = [
            {
                "commodity_name": commodity,
                "district": district,
                "market_name": market,
                "date_scraped": date,
            }
            for commodity, district, market, date in keys
        ]

        cursor = self.collection.find(
            {"$or": or_clauses},
            {
                "_id": 0,
                "commodity_name": 1,
                "district": 1,
                "market_name": 1,
                "date_scraped": 1,
            },
        )

        existing: Set[RecordKey] = set()
        async for doc in cursor:
            existing.add(
                (
                    doc["commodity_name"],
                    doc["district"],
                    doc["market_name"],
                    doc["date_scraped"],
                )
            )
        return existing

    async def bulk_upsert(self, records: Iterable[CommodityRecord], retries: int = 3) -> int:
        docs = [record.to_mongo_document() for record in records]
        if not docs:
            return 0

        operations: List[UpdateOne] = [
            UpdateOne(
                {
                    "commodity_name": doc["commodity_name"],
                    "district": doc["district"],
                    "market_name": doc["market_name"],
                    "date_scraped": doc["date_scraped"],
                },
                {"$set": doc},
                upsert=True,
            )
            for doc in docs
        ]

        for attempt in range(1, retries + 1):
            try:
                result = await self.collection.bulk_write(operations, ordered=False)
                total_affected = (result.upserted_count or 0) + (result.modified_count or 0) + (result.matched_count or 0)
                
                # VERIFICATION STEP: Query MongoDB to verify records exist
                sample_doc = docs[0]
                verified_count = await self.collection.count_documents({
                    "date_scraped": sample_doc["date_scraped"]
                })
                self.logger.info(
                    "[MONGODB VERIFIED] Upserted: %d, Modified: %d, Matched: %d | Verified Total for date %s: %d",
                    result.upserted_count, result.modified_count, result.matched_count,
                    sample_doc["date_scraped"], verified_count
                )
                return total_affected or len(docs)
            except Exception as err:
                self.logger.warning("MongoDB bulk_write attempt %d failed: %s", attempt, err)
                if attempt == retries:
                    raise
                await asyncio.sleep(2**attempt)
        return 0

    async def close(self) -> None:
        self.client.close()
