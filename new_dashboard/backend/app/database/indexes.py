"""
Database Index Initialization for HarvestHub New Dashboard (Phase 1).

All indexes are idempotent and non-destructive:
- Never drops databases, collections, documents, or existing indexes.
- Re-running create_indexes() safely verifies existing index definitions.

Index -> Query Mapping:
- users.email (unique)
    Enforces unique lowercased emails and serves UserRepository.find_by_email / login lookup.
- profiles.owner_id (unique)
    Enforces 1:1 user-to-profile isolation and serves ProfileRepository.get_my_profile.
- sales (owner_id, sale_date desc)
    Serves a customer's chronological sales history list sorted newest-first without collection scan.
- sales (owner_id, commodity_name, sale_date)
    Serves a customer's per-commodity sales filtering and date-range aggregation.
- refresh_tokens.token_hash (unique)
    Prevents duplicate stored token hashes and serves O(log n) token lookup/rotation.
- refresh_tokens.expires_at (TTL, expireAfterSeconds=0)
    Automatically purges expired refresh tokens via MongoDB's background TTL monitor.
- audit_logs (actor_id, created_at desc)
    Serves investigations/queries for all actions performed by a given actor, newest-first.
- audit_logs (action, created_at desc)
    Serves compliance filtering by action code (e.g., LOGIN_FAILED, SALE_DELETED), newest-first.
- market_prices (commodity_name, district, market_name, date_scraped desc)
    Serves PublicPriceRepository.get_latest_price and list_history directly from the index.
"""
import logging
from typing import Any, Dict, List

from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING, IndexModel

logger = logging.getLogger("harvesthub.database.indexes")

INDEX_DEFINITIONS: Dict[str, List[IndexModel]] = {
    "users": [
        IndexModel(
            [("email", ASCENDING)],
            unique=True,
            name="idx_users_email_unique",
        ),
    ],
    "profiles": [
        IndexModel(
            [("owner_id", ASCENDING)],
            unique=True,
            name="idx_profiles_owner_id_unique",
        ),
    ],
    "sales": [
        IndexModel(
            [("owner_id", ASCENDING), ("sale_date", DESCENDING)],
            name="idx_sales_owner_date_desc",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("commodity_name", ASCENDING), ("sale_date", ASCENDING)],
            name="idx_sales_owner_commodity_date",
        ),
    ],
    "refresh_tokens": [
        IndexModel(
            [("token_hash", ASCENDING)],
            unique=True,
            name="idx_refresh_tokens_token_hash_unique",
        ),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="idx_refresh_tokens_expires_at_ttl",
        ),
    ],
    "audit_logs": [
        IndexModel(
            [("actor_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_audit_logs_actor_created_at",
        ),
        IndexModel(
            [("action", ASCENDING), ("created_at", DESCENDING)],
            name="idx_audit_logs_action_created_at",
        ),
    ],
    "market_prices": [
        IndexModel(
            [
                ("commodity_name", ASCENDING),
                ("district", ASCENDING),
                ("market_name", ASCENDING),
                ("date_scraped", DESCENDING),
            ],
            name="idx_market_prices_lookup",
        ),
    ],
}


async def create_indexes(db: AsyncIOMotorDatabase) -> Dict[str, Any]:
    """
    Idempotently ensure all Phase 1 indexes across managed collections.
    Never drops collections or existing data.
    """
    results: Dict[str, Any] = {}
    logger.info("Verifying and ensuring Phase 1 database indexes...")

    for collection_name, indexes in INDEX_DEFINITIONS.items():
        try:
            collection = db[collection_name]
            created_names = await collection.create_indexes(indexes)
            results[collection_name] = {
                "status": "success",
                "indexes": created_names,
                "count": len(created_names),
            }
            logger.debug(
                "Ensured %d indexes on '%s': %s",
                len(created_names),
                collection_name,
                created_names,
            )
        except Exception as exc:
            logger.warning(
                "Failed creating indexes on collection '%s': %s",
                collection_name,
                str(exc),
            )
            results[collection_name] = {
                "status": "error",
                "error": str(exc),
                "count": 0,
            }

    logger.info(
        "Database index verification completed for %d collections.",
        len(INDEX_DEFINITIONS),
    )
    return results
