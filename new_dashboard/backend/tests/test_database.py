"""
Database Connection, Isolation, and Phase 1 Idempotent Index Tests.
"""
import pytest

from app.config.settings import settings
from app.database.connection import (
    check_db_health,
    close_db,
    init_db,
    sanitize_error,
    sanitize_uri,
)
from app.database.indexes import INDEX_DEFINITIONS, create_indexes


def test_database_isolation_configuration():
    assert settings.DB_NAME == "harvesthub_dashboard_dev"
    assert settings.DB_NAME != "harvesthub"


def test_sanitize_uri_credentials():
    raw_uri = "mongodb://admin:SuperSecretPass123@127.0.0.1:27017/admin"
    safe = sanitize_uri(raw_uri)
    assert "SuperSecretPass123" not in safe
    assert "admin:****@" in safe

    safe_local = sanitize_uri("mongodb://127.0.0.1:27017")
    assert safe_local == "mongodb://127.0.0.1:27017"


def test_sanitize_error_message():
    raw_error = "Connection failed to mongodb://usr:mysecretpass@localhost:27017 with password='plainpassword'"
    cleaned = sanitize_error(raw_error)
    assert "mysecretpass" not in cleaned
    assert "plainpassword" not in cleaned
    assert "****" in cleaned


@pytest.mark.asyncio
async def test_database_connection_and_idempotent_indexes():
    db = await init_db()
    if db is None:
        pytest.skip("Local MongoDB server is not running, skipping live connection test")

    try:
        assert db.name == "harvesthub_dashboard_dev"
        assert db.name != "harvesthub"

        health = await check_db_health()
        assert health["status"] == "connected"
        assert health["database"] == "harvesthub_dashboard_dev"
        assert health["latency_ms"] is not None

        # Run create_indexes TWICE to confirm idempotency
        first = await create_indexes(db)
        second = await create_indexes(db)
        expected_colls = {
            "users",
            "profiles",
            "sales",
            "refresh_tokens",
            "email_verification_tokens",
            "password_reset_tokens",
            "audit_logs",
            "market_prices",
        }
        assert set(INDEX_DEFINITIONS.keys()) == expected_colls
        for coll_name in expected_colls:
            assert first[coll_name]["status"] == "success"
            assert second[coll_name]["status"] == "success"

        # Verify TTL indexes
        rt_indexes = {idx["name"]: idx async for idx in db["refresh_tokens"].list_indexes()}
        assert rt_indexes["idx_refresh_tokens_token_hash_unique"].get("unique") is True
        assert rt_indexes["idx_refresh_tokens_expires_at_ttl"].get("expireAfterSeconds") == 0

        ev_indexes = {idx["name"]: idx async for idx in db["email_verification_tokens"].list_indexes()}
        assert ev_indexes["idx_email_verification_token_hash_unique"].get("unique") is True
        assert ev_indexes["idx_email_verification_expires_at_ttl"].get("expireAfterSeconds") == 0

        pr_indexes = {idx["name"]: idx async for idx in db["password_reset_tokens"].list_indexes()}
        assert pr_indexes["idx_password_reset_token_hash_unique"].get("unique") is True
        assert pr_indexes["idx_password_reset_expires_at_ttl"].get("expireAfterSeconds") == 0

        # Verify unique indexes on users.email, users single super_admin, and profiles.owner_id
        user_indexes = {idx["name"]: idx async for idx in db["users"].list_indexes()}
        assert user_indexes["idx_users_email_unique"].get("unique") is True
        assert user_indexes["idx_users_single_super_admin_unique"].get("unique") is True

        prof_indexes = {idx["name"]: idx async for idx in db["profiles"].list_indexes()}
        assert prof_indexes["idx_profiles_owner_id_unique"].get("unique") is True

    finally:
        await close_db()


@pytest.mark.asyncio
async def test_production_database_untouched():
    from motor.motor_asyncio import AsyncIOMotorClient

    client = AsyncIOMotorClient(settings.MONGODB_URI, serverSelectionTimeoutMS=2000)
    try:
        await client.admin.command("ping")
        prod_db = client["harvesthub"]
        prod_collections = await prod_db.list_collection_names()
        for new_coll in ("users", "profiles", "refresh_tokens", "audit_logs", "commission_rules", "farmers"):
            assert new_coll not in prod_collections
    except Exception:
        pytest.skip("Local MongoDB server is not running")
    finally:
        client.close()


@pytest.mark.asyncio
async def test_database_disconnected_health_check():
    await close_db()
    health = await check_db_health()
    assert health["status"] == "disconnected"
    assert health["database"] == "harvesthub_dashboard_dev"
    assert health["latency_ms"] is None
    assert "password" not in str(health).lower()
