"""
MongoDB Connection Layer for HarvestHub New Dashboard.
Provides asynchronous connection management, pooling, lifecycle events, and safe health checks.
Strictly connects to isolated development database (harvesthub_dashboard_dev).
"""
import logging
import time
import re
from typing import Optional, Dict, Any
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo.errors import PyMongoError, ServerSelectionTimeoutError

from app.config.settings import settings

logger = logging.getLogger("harvesthub.database")

# Global client and database references
_mongo_client: Optional[AsyncIOMotorClient] = None
_mongo_db: Optional[AsyncIOMotorDatabase] = None


def sanitize_uri(uri: str) -> str:
    """Mask credentials in MongoDB URI for safe logging."""
    return re.sub(r"://([^:]+):([^@]+)@", r"://\1:****@", uri)


def sanitize_error(error_msg: str) -> str:
    """Strip potential credentials or sensitive tokens from error messages."""
    cleaned = re.sub(r"://([^:]+):([^@]+)@", r"://\1:****@", error_msg)
    cleaned = re.sub(r"password=['\"][^'\"]+['\"]", "password='****'", cleaned, flags=re.IGNORECASE)
    return cleaned


async def init_db() -> Optional[AsyncIOMotorDatabase]:
    """
    Initialize the asynchronous MongoDB client with connection pooling and timeouts.
    Gracefully degrades if MongoDB is unreachable during startup.
    """
    global _mongo_client, _mongo_db

    safe_uri = sanitize_uri(settings.MONGODB_URI)
    logger.info(
        "Initializing MongoDB connection to database '%s' at %s (min_pool=%d, max_pool=%d)",
        settings.MONGODB_DATABASE,
        safe_uri,
        settings.MONGODB_MIN_POOL_SIZE,
        settings.MONGODB_MAX_POOL_SIZE,
    )

    try:
        _mongo_client = AsyncIOMotorClient(
            settings.MONGODB_URI,
            minPoolSize=settings.MONGODB_MIN_POOL_SIZE,
            maxPoolSize=settings.MONGODB_MAX_POOL_SIZE,
            serverSelectionTimeoutMS=settings.MONGODB_TIMEOUT_MS,
            connectTimeoutMS=settings.MONGODB_TIMEOUT_MS,
            socketTimeoutMS=settings.MONGODB_TIMEOUT_MS,
        )

        _mongo_db = _mongo_client[settings.MONGODB_DATABASE]

        # Verify connectivity via ping
        start_time = time.perf_counter()
        await _mongo_db.command("ping")
        latency_ms = (time.perf_counter() - start_time) * 1000

        logger.info(
            "MongoDB connected successfully to '%s' (ping: %.2fms)",
            settings.MONGODB_DATABASE,
            latency_ms,
        )

        # Non-destructively initialize indexes
        from app.database.indexes import create_indexes
        await create_indexes(_mongo_db)

        return _mongo_db

    except ServerSelectionTimeoutError as exc:
        sanitized = sanitize_error(str(exc))
        logger.warning(
            "MongoDB is currently offline or unreachable at %s: %s. Application running in degraded mode.",
            safe_uri,
            sanitized,
        )
        return None
    except PyMongoError as exc:
        sanitized = sanitize_error(str(exc))
        logger.warning(
            "Failed to initialize MongoDB connection to '%s': %s. Application running in degraded mode.",
            settings.MONGODB_DATABASE,
            sanitized,
        )
        return None
    except Exception as exc:
        sanitized = sanitize_error(str(exc))
        logger.error(
            "Unexpected error connecting to MongoDB database '%s': %s",
            settings.MONGODB_DATABASE,
            sanitized,
        )
        return None


async def close_db() -> None:
    """Safely close the MongoDB client connection pool."""
    global _mongo_client, _mongo_db
    if _mongo_client:
        logger.info("Closing MongoDB connection pool for '%s'...", settings.MONGODB_DATABASE)
        _mongo_client.close()
        _mongo_client = None
        _mongo_db = None
        logger.info("MongoDB connection pool closed.")


def get_client() -> Optional[AsyncIOMotorClient]:
    """Return the active MongoDB client instance."""
    return _mongo_client


def get_database() -> Optional[AsyncIOMotorDatabase]:
    """Return the active isolated MongoDB database instance."""
    global _mongo_client, _mongo_db
    if _mongo_db is not None:
        return _mongo_db
    if _mongo_client is not None:
        _mongo_db = _mongo_client[settings.MONGODB_DATABASE]
        return _mongo_db
    return None


async def check_db_health() -> Dict[str, Any]:
    """
    Check MongoDB connectivity and latency safely without exposing credentials.
    Returns safe diagnostic status dict.
    """
    global _mongo_client, _mongo_db

    target_db = settings.MONGODB_DATABASE

    if _mongo_client is None:
        return {
            "status": "disconnected",
            "database": target_db,
            "latency_ms": None,
            "error": "MongoDB client is not initialized",
        }

    try:
        start_time = time.perf_counter()
        db = _mongo_db if _mongo_db is not None else _mongo_client[target_db]
        # Run lightweight ping command
        await db.command("ping")
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        return {
            "status": "connected",
            "database": target_db,
            "latency_ms": latency_ms,
            "error": None,
        }
    except ServerSelectionTimeoutError:
        return {
            "status": "disconnected",
            "database": target_db,
            "latency_ms": None,
            "error": "Server selection timeout: MongoDB host unreachable",
        }
    except PyMongoError as exc:
        return {
            "status": "degraded",
            "database": target_db,
            "latency_ms": None,
            "error": sanitize_error(str(exc)),
        }
    except Exception as exc:
        return {
            "status": "disconnected",
            "database": target_db,
            "latency_ms": None,
            "error": sanitize_error(str(exc)),
        }
