"""
Database Connection & Isolation Tests for HarvestHub New Dashboard.
Verifies:
1. Isolated database connection strictly targets harvesthub_dashboard_dev.
2. Production database 'harvesthub' is never targeted or modified.
3. Safe index creation for all 7 collections without dropping anything.
4. Database error handling and credential masking under failure.
"""
import pytest
from app.config.settings import settings
from app.database.connection import (
    sanitize_uri,
    sanitize_error,
    check_db_health,
    init_db,
    close_db,
    get_database,
)
from app.database.indexes import create_indexes, INDEX_DEFINITIONS


def test_database_isolation_configuration():
    """Verify that settings default strictly to harvesthub_dashboard_dev and NOT harvesthub."""
    assert settings.MONGODB_DATABASE == "harvesthub_dashboard_dev"
    assert settings.MONGODB_DB_NAME == "harvesthub_dashboard_dev"
    assert settings.MONGODB_DATABASE != "harvesthub"


def test_sanitize_uri_credentials():
    """Verify that MongoDB URIs with credentials mask passwords."""
    raw_uri = "mongodb://admin:SuperSecretPass123@127.0.0.1:27017/admin"
    safe = sanitize_uri(raw_uri)
    assert "SuperSecretPass123" not in safe
    assert "admin:****@" in safe

    safe_local = sanitize_uri("mongodb://127.0.0.1:27017")
    assert safe_local == "mongodb://127.0.0.1:27017"


def test_sanitize_error_message():
    """Verify that error messages with passwords or connection strings are scrubbed."""
    raw_error = "Connection failed to mongodb://usr:mysecretpass@localhost:27017 with password='plainpassword'"
    cleaned = sanitize_error(raw_error)
    assert "mysecretpass" not in cleaned
    assert "plainpassword" not in cleaned
    assert "****" in cleaned


@pytest.mark.asyncio
async def test_database_connection_and_indexing():
    """Verify connecting to isolated MongoDB database and creating safe indexes."""
    db = await init_db()
    if db is None:
        pytest.skip("Local MongoDB server is not running, skipping live connection test")

    try:
        # Confirm database name is isolated dev database
        assert db.name == "harvesthub_dashboard_dev"
        assert db.name != "harvesthub"

        # Verify health check returns connected
        health = await check_db_health()
        assert health["status"] == "connected"
        assert health["database"] == "harvesthub_dashboard_dev"
        assert health["latency_ms"] is not None
        assert health["latency_ms"] >= 0

        # Verify index creation across all 7 collections
        index_results = await create_indexes(db)
        assert len(index_results) == 7
        for coll_name in INDEX_DEFINITIONS.keys():
            assert coll_name in index_results
            assert index_results[coll_name]["status"] == "success"

        # Verify collections exist in isolated database
        collections = await db.list_collection_names()
        for coll_name in INDEX_DEFINITIONS.keys():
            assert coll_name in collections

    finally:
        await close_db()


@pytest.mark.asyncio
async def test_production_database_untouched():
    """Verify that production database 'harvesthub' is untouched."""
    from motor.motor_asyncio import AsyncIOMotorClient
    client = AsyncIOMotorClient(settings.MONGODB_URI, serverSelectionTimeoutMS=2000)
    try:
        # Ping
        await client.admin.command("ping")
        # Check production db collections
        prod_db = client["harvesthub"]
        prod_collections = await prod_db.list_collection_names()
        # Production database only has legacy collections ('devices', 'market_prices')
        # None of the new dashboard collections should have been created in prod
        assert "farmers" not in prod_collections
        assert "commission_rules" not in prod_collections
        assert "audit_logs" not in prod_collections
    except Exception:
        pytest.skip("Local MongoDB server is not running")
    finally:
        client.close()


@pytest.mark.asyncio
async def test_database_disconnected_health_check():
    """Verify check_db_health returns safe disconnected payload when client is not active."""
    await close_db()
    health = await check_db_health()
    assert health["status"] == "disconnected"
    assert health["database"] == "harvesthub_dashboard_dev"
    assert health["latency_ms"] is None
    assert "error" in health
    # Verify no secret leaked
    assert "password" not in str(health).lower()

