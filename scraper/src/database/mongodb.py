"""Persist distinct prices in bounded batches, with confirmed change reports."""

import asyncio
from dataclasses import dataclass, field
import logging
from typing import Iterable, Set

from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import IndexModel, UpdateOne
from pymongo.errors import AutoReconnect

from database.repository import PriceRepository, RecordKey
from models.commodity import CommodityRecord


KEY_FIELDS = ("commodity_name", "district", "market_name", "date_scraped", "variety", "unit")
PRICE_FIELDS = ("price", "price_min", "price_max")
LEGACY_INDEX = "etl_unique_crop_price_index"
IDENTITY_INDEX = "etl_unique_price_v2"


def identity_index():
    return IndexModel([(name, 1) for name in KEY_FIELDS], unique=True, name=IDENTITY_INDEX)


def document_key(doc: dict) -> RecordKey:
    return (doc["commodity_name"], doc["district"], doc["market_name"],
            doc["date_scraped"], doc.get("variety") or "", doc.get("unit") or "Kg")


@dataclass
class BatchResult:
    inserted: list[CommodityRecord] = field(default_factory=list)
    updated: list[CommodityRecord] = field(default_factory=list)
    unchanged: list[CommodityRecord] = field(default_factory=list)
    price_changes: list[CommodityRecord] = field(default_factory=list)


class MongoPriceRepository(PriceRepository):
    def __init__(self, mongodb_url: str, database_name: str, logger: logging.Logger):
        self.client = AsyncIOMotorClient(mongodb_url)
        self.db = self.client[database_name]
        self.collection = self.db["market_prices"]
        self.logger = logger

    async def ensure_indexes(self) -> None:
        indexes = await self.collection.index_information()
        for name, spec in indexes.items():
            if spec.get("unique") and {k for k, _ in spec["key"]} == set(KEY_FIELDS[:4]):
                raise RuntimeError(
                    f"Index {name} prevents variety-specific prices. Back up the database "
                    "and follow scraper/ETL_ARCHITECTURE.md before starting this worker."
                )
        await self.collection.create_indexes([
            identity_index(),
            IndexModel([("date_scraped", -1)], name="etl_date_index"),
            IndexModel([("commodity_name", 1)], name="etl_commodity_index"),
            IndexModel([("district", 1), ("market_name", 1)], name="etl_market_lookup_index"),
        ])

    async def _existing(self, records: list[CommodityRecord]) -> dict[RecordKey, dict]:
        # Match legacy documents that omitted the variety or default unit.
        clauses = [dict(zip(KEY_FIELDS[:4], key)) for key in {r.key[:4] for r in records}]
        if not clauses:
            return {}
        found = {}
        async for doc in self.collection.find({"$or": clauses}):
            key = document_key(doc)
            if key in found:
                raise ValueError(f"Multiple stored prices share identity {key!r}; reconcile before import.")
            found[key] = doc
        return found

    async def existing_keys(self, records: Iterable[CommodityRecord]) -> Set[RecordKey]:
        data = list(records)
        return {r.key for r in data}.intersection(await self._existing(data))

    async def bulk_upsert(self, records: Iterable[CommodityRecord], retries: int = 3) -> BatchResult:
        """Ignore scrape timestamp changes. Return only acknowledged changes for notifications."""
        data = list({r.key: r for r in records}.values())
        for attempt in range(max(1, retries)):
            try:
                return await self._persist(data)
            except AutoReconnect:
                if attempt + 1 >= retries:
                    raise
                self.logger.warning("Mongo connection lost. Rechecking persisted prices before retry.")
                await asyncio.sleep(2 ** (attempt + 1))

    async def _persist(self, data: list[CommodityRecord]) -> BatchResult:
        existing = await self._existing(data)
        changes = BatchResult()
        operations = []
        for record in data:
            doc = record.to_mongo_document()
            previous = existing.get(record.key)
            if previous is None:
                selector = dict(zip(KEY_FIELDS, record.key))
                operations.append(UpdateOne(selector, {"$setOnInsert": doc}, upsert=True))
                changes.inserted.append(record)
                continue
            if all(previous.get(k) == v for k, v in doc.items() if k != "scraped_at"):
                changes.unchanged.append(record)
                continue
            # Compare and set: another writer must not have replaced this observation.
            selector = {"_id": previous["_id"], "scraped_at": previous.get("scraped_at")}
            operations.append(UpdateOne(selector, {"$set": doc}))
            changes.updated.append(record)
            if any(previous.get(k) != doc[k] for k in PRICE_FIELDS):
                changes.price_changes.append(record)

        if operations:
            result = await self.collection.bulk_write(operations, ordered=False)
            if (result.upserted_count != len(changes.inserted)
                    or result.modified_count != len(changes.updated)):
                raise RuntimeError("Concurrent price change detected. Rerun collection to reconcile.")
        return changes

    async def close(self) -> None:
        self.client.close()
