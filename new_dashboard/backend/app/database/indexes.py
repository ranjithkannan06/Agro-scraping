"""
Database Index Initialization for HarvestHub New Dashboard.
Safely and non-destructively ensures required indexes across all 7 dashboard collections.
NEVER drops databases, collections, or existing data.
"""
import logging
from typing import Dict, List, Any
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING, IndexModel

logger = logging.getLogger("harvesthub.database.indexes")

# Index definitions for all 7 dashboard collections
INDEX_DEFINITIONS: Dict[str, List[IndexModel]] = {
    "farmers": [
        IndexModel(
            [("firebaseUid", ASCENDING)],
            unique=True,
            sparse=True,
            name="idx_farmers_firebase_uid_unique_sparse",
        ),
        IndexModel([("district", ASCENDING)], name="idx_farmers_district"),
        IndexModel([("phone", ASCENDING)], name="idx_farmers_phone"),
        IndexModel([("email", ASCENDING)], sparse=True, name="idx_farmers_email_sparse"),
        IndexModel([("status", ASCENDING)], name="idx_farmers_status"),
        IndexModel([("createdAt", DESCENDING)], name="idx_farmers_created_at"),
    ],
    "products": [
        IndexModel([("name", ASCENDING)], unique=True, name="idx_products_name_unique"),
        IndexModel([("category", ASCENDING)], name="idx_products_category"),
        IndexModel([("status", ASCENDING)], name="idx_products_status"),
    ],
    "market_prices": [
        # Compound index for fast queries: district + productId + priceDate
        IndexModel(
            [("district", ASCENDING), ("productId", ASCENDING), ("priceDate", DESCENDING)],
            name="idx_market_prices_district_product_date",
        ),
        IndexModel([("priceDate", DESCENDING)], name="idx_market_prices_date"),
        IndexModel([("district", ASCENDING)], name="idx_market_prices_district"),
        IndexModel([("productId", ASCENDING)], name="idx_market_prices_product_id"),
    ],
    "sales": [
        # Compound indexes for farmer sales history and district sales reporting
        IndexModel(
            [("farmerId", ASCENDING), ("saleDate", DESCENDING)],
            name="idx_sales_farmer_date",
        ),
        IndexModel(
            [("district", ASCENDING), ("saleDate", DESCENDING)],
            name="idx_sales_district_date",
        ),
        IndexModel([("saleDate", DESCENDING)], name="idx_sales_date"),
        IndexModel([("productId", ASCENDING)], name="idx_sales_product_id"),
        IndexModel([("status", ASCENDING)], name="idx_sales_status"),
    ],
    "expenses": [
        IndexModel(
            [("farmerId", ASCENDING), ("expenseDate", DESCENDING)],
            name="idx_expenses_farmer_date",
        ),
        IndexModel([("category", ASCENDING)], name="idx_expenses_category"),
        IndexModel([("expenseDate", DESCENDING)], name="idx_expenses_date"),
    ],
    "commission_rules": [
        IndexModel([("name", ASCENDING)], name="idx_commission_rules_name"),
        IndexModel([("status", ASCENDING)], name="idx_commission_rules_status"),
        IndexModel([("effectiveFrom", ASCENDING)], name="idx_commission_rules_effective_from"),
        IndexModel([("effectiveTo", ASCENDING)], name="idx_commission_rules_effective_to"),
    ],
    "audit_logs": [
        IndexModel(
            [("targetType", ASCENDING), ("targetId", ASCENDING)],
            name="idx_audit_logs_target",
        ),
        IndexModel([("actorId", ASCENDING)], name="idx_audit_logs_actor"),
        IndexModel([("createdAt", DESCENDING)], name="idx_audit_logs_created_at"),
    ],
}


async def create_indexes(db: AsyncIOMotorDatabase) -> Dict[str, Any]:
    """
    Ensure all indexes are created across collections.
    This operation is non-destructive (uses create_indexes which is idempotent).
    Returns a summary of created or verified index names per collection.
    """
    results: Dict[str, Any] = {}
    logger.info("Verifying and ensuring database indexes for all collections...")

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
                "Ensured %d indexes on collection '%s': %s",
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

    logger.info("Database index verification completed for %d collections.", len(INDEX_DEFINITIONS))
    return results
