"""
Database Index Initialization for HarvestHub New Dashboard (Phase 1 + Phase 2).

All indexes are idempotent and non-destructive:
- Never drops databases, collections, documents, or existing indexes.
- Re-running create_indexes() safely verifies existing index definitions.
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
        IndexModel(
            [("role", ASCENDING)],
            unique=True,
            partialFilterExpression={"role": "super_admin"},
            name="idx_users_single_super_admin_unique",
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
        IndexModel(
            [("family_id", ASCENDING)],
            name="idx_refresh_tokens_family_id",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("revoked_at", ASCENDING)],
            name="idx_refresh_tokens_user_revoked",
        ),
    ],
    "email_verification_tokens": [
        IndexModel(
            [("token_hash", ASCENDING)],
            unique=True,
            name="idx_email_verification_token_hash_unique",
        ),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="idx_email_verification_expires_at_ttl",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("used_at", ASCENDING)],
            name="idx_email_verification_user_used",
        ),
    ],
    "password_reset_tokens": [
        IndexModel(
            [("token_hash", ASCENDING)],
            unique=True,
            name="idx_password_reset_token_hash_unique",
        ),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="idx_password_reset_expires_at_ttl",
        ),
        IndexModel(
            [("user_id", ASCENDING), ("purpose", ASCENDING), ("used_at", ASCENDING)],
            name="idx_password_reset_user_purpose_used",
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
    Idempotently ensure all Phase 1 + Phase 2 indexes across managed collections.
    Never drops collections or existing data.
    """
    results: Dict[str, Any] = {}
    logger.info("Verifying and ensuring database indexes...")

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
