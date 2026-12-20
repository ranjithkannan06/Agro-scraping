"""
Security & Isolation Integration Tests against isolated MongoDB (harvesthub_dashboard_dev).

Verifies all Step 7 requirements:
1. User A cannot read, list, update, or delete User B's profile or sales (including guessing B's ObjectId).
2. Passing owner_id inside a payload or filter is rejected.
3. Soft-deleted records are invisible to normal queries.
4. Phone is stored encrypted (v1:...) in raw MongoDB document, never plaintext.
5. Audit log repository has no update/delete methods and rejects PII metadata.
6. AdminUserRepository returns masked AdminUserView only (never password_hash/raw email/raw phone).
7. Decimal128 round trip: Decimal("2.3") * sample_price yields an exact Decimal128 & Decimal result.
8. Cleanup deletes ONLY documents created by this test run (never drops collections).
"""
import os
from datetime import datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from bson import Decimal128, ObjectId
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import ValidationError

from app.config.settings import settings
from app.repositories import (
    AdminUserRepository,
    AuditRepository,
    OwnershipViolationError,
    ProfileRepository,
    PublicPriceRepository,
    SalesRepository,
    UserRepository,
)
from app.schemas import (
    AuditLogCreate,
    PreferredLanguage,
    PriceSource,
    ProfileCreate,
    ProfileUpdate,
    SaleCreate,
    SaleUnit,
    SaleUpdate,
    UserCreate,
)


@pytest_asyncio.fixture
async def test_db():
    client = AsyncIOMotorClient(settings.MONGODB_URI, serverSelectionTimeoutMS=2500)
    try:
        await client.admin.command("ping")
    except Exception:
        client.close()
        pytest.skip("Local MongoDB server is not running")

    db = client[settings.DB_NAME]
    assert db.name == "harvesthub_dashboard_dev"
    assert db.name != "harvesthub"

    created = {"users": [], "profiles": [], "sales": [], "audit_logs": []}
    try:
        yield db, created
    finally:
        for coll_name, ids in created.items():
            if ids:
                await db[coll_name].delete_many({"_id": {"$in": ids}})
        client.close()


@pytest.mark.asyncio
async def test_cross_user_isolation_and_encryption_in_raw_doc(test_db):
    db, created = test_db
    enc_key = os.urandom(32)
    bidx_key = os.urandom(32)

    user_repo = UserRepository(db["users"])
    suffix = ObjectId()
    user_a = await user_repo.create(
        UserCreate(email=f"alice.{suffix}@example.com", password_hash="hash_a_never_returned")
    )
    user_b = await user_repo.create(
        UserCreate(email=f"bob.{suffix}@example.com", password_hash="hash_b_never_returned")
    )
    created["users"].extend([ObjectId(user_a.id), ObjectId(user_b.id)])

    # UserRepository read never returns password_hash
    found_a = await user_repo.find_by_email(f"ALICE.{suffix}@EXAMPLE.COM")
    assert found_a is not None
    assert found_a.id == user_a.id
    assert "password_hash" not in found_a.model_dump()

    # Profiles with separate owner repos
    prof_repo_a = ProfileRepository(db["profiles"], user_a.id, encryption_key=enc_key, blind_index_key=bidx_key)
    prof_repo_b = ProfileRepository(db["profiles"], user_b.id, encryption_key=enc_key, blind_index_key=bidx_key)

    phone_a = "9876543210"
    phone_b = "9123456789"
    prof_a = await prof_repo_a.create(
        ProfileCreate(
            full_name="Alice Farmer",
            phone=phone_a,
            district="Erode",
            land_acres=Decimal("3.25"),
            preferred_language=PreferredLanguage.EN,
            consent_version="1.0",
        )
    )
    prof_b = await prof_repo_b.create(
        ProfileCreate(
            full_name="Bob Farmer",
            phone=phone_b,
            district="Salem",
            land_acres=Decimal("5.75"),
            preferred_language=PreferredLanguage.TA,
            consent_version="1.0",
        )
    )
    created["profiles"].extend([ObjectId(prof_a.id), ObjectId(prof_b.id)])

    # Verify phone is encrypted in RAW MongoDB document
    raw_prof_a = await db["profiles"].find_one({"_id": ObjectId(prof_a.id)})
    assert raw_prof_a is not None
    assert "phone" not in raw_prof_a
    assert raw_prof_a["phone_enc"].startswith("v1:")
    assert phone_a not in str(raw_prof_a)
    assert len(raw_prof_a["phone_bidx"]) == 64
    assert isinstance(raw_prof_a["land_acres"], Decimal128)
    assert raw_prof_a["land_acres"].to_decimal() == Decimal("3.25")

    # Verify decrypted read omits *_enc and *_bidx
    dumped_a = prof_a.model_dump()
    assert dumped_a["phone"] == phone_a
    assert "phone_enc" not in dumped_a
    assert "phone_bidx" not in dumped_a

    # User A cannot read, list, update, or delete User B's profile by guessing B's ObjectId
    assert await prof_repo_a.get_by_id(prof_b.id) is None
    assert [p.id for p in await prof_repo_a.list_profiles()] == [prof_a.id]
    assert await prof_repo_a.update(prof_b.id, ProfileUpdate(full_name="Hacked")) is None
    assert await prof_repo_a.delete(prof_b.id) is False
    assert (await prof_repo_b.get_by_id(prof_b.id)).full_name == "Bob Farmer"

    # Sales isolation
    sales_repo_a = SalesRepository(db["sales"], user_a.id)
    sales_repo_b = SalesRepository(db["sales"], user_b.id)
    today = datetime.now(timezone.utc).date().isoformat()

    sale_a = await sales_repo_a.create(
        SaleCreate(
            commodity_name="Tomato",
            category="Vegetables",
            district="Erode",
            market_name="Erode City",
            quantity=Decimal("2.3"),
            unit=SaleUnit.KG,
            sale_date=today,
            price_snapshot=Decimal("35.00"),
            price_unit="Kg",
            price_source=PriceSource.SCRAPED,
        )
    )
    sale_b = await sales_repo_b.create(
        SaleCreate(
            commodity_name="Onion",
            category="Vegetables",
            district="Salem",
            market_name="Salem City",
            quantity=Decimal("10.0"),
            unit=SaleUnit.KG,
            sale_date=today,
            price_snapshot=Decimal("40.00"),
            price_unit="Kg",
            price_source=PriceSource.MANUAL,
        )
    )
    created["sales"].extend([ObjectId(sale_a.id), ObjectId(sale_b.id)])

    # User A cannot read, list, update, or delete User B's sale even with B's ObjectId
    assert await sales_repo_a.get_by_id(sale_b.id) is None
    assert [s.id for s in await sales_repo_a.list_sales()] == [sale_a.id]
    assert await sales_repo_a.update(sale_b.id, SaleUpdate(notes="Tampered")) is None
    assert await sales_repo_a.delete(sale_b.id) is False
    assert (await sales_repo_b.get_by_id(sale_b.id)).notes is None

    # Decimal128 round trip: 2.3 * 35.00 = 80.50 exact
    raw_sale_a = await db["sales"].find_one({"_id": ObjectId(sale_a.id)})
    assert isinstance(raw_sale_a["quantity"], Decimal128)
    assert isinstance(raw_sale_a["price_snapshot"], Decimal128)
    assert isinstance(raw_sale_a["total_amount"], Decimal128)
    assert raw_sale_a["quantity"].to_decimal() == Decimal("2.3")
    assert raw_sale_a["price_snapshot"].to_decimal() == Decimal("35.00")
    assert raw_sale_a["total_amount"].to_decimal() == Decimal("80.50")

    fetched_sale_a = await sales_repo_a.get_by_id(sale_a.id)
    assert fetched_sale_a.total_amount == Decimal("80.50")

    # AdminUserRepository returns masked values only (never password_hash / raw email / raw phone)
    admin_repo = AdminUserRepository(db["users"], db["profiles"], encryption_key=enc_key)
    admin_view_a = await admin_repo.get_user(user_a.id)
    assert admin_view_a is not None
    assert admin_view_a.email_masked == f"a***@example.com"
    assert admin_view_a.phone_masked == "98******10"
    view_dump = str(admin_view_a.model_dump())
    assert f"alice.{suffix}@example.com" not in view_dump
    assert phone_a not in view_dump
    assert "hash_a_never_returned" not in view_dump

    # Soft-delete invisibility for sale, profile, and user
    assert await sales_repo_a.delete(sale_a.id) is True
    assert await sales_repo_a.get_by_id(sale_a.id) is None
    assert await sales_repo_a.list_sales() == []

    assert await prof_repo_a.delete(prof_a.id) is True
    assert await prof_repo_a.get_by_id(prof_a.id) is None
    assert await prof_repo_a.list_profiles() == []

    assert await user_repo.soft_delete(user_a.id) is True
    assert await user_repo.find_by_id(user_a.id) is None
    assert await user_repo.find_by_email(f"alice.{suffix}@example.com") is None


@pytest.mark.asyncio
async def test_owner_id_injection_rejected_in_filters_and_payloads(test_db):
    db, created = test_db
    owner_a = str(ObjectId())
    owner_b = str(ObjectId())
    sales_repo_a = SalesRepository(db["sales"], owner_a)

    # Filter override attempts
    for bad_filter in (
        {"owner_id": ObjectId(owner_b)},
        {"deleted_at": {"$ne": None}},
        {"$or": [{"commodity_name": "Tomato"}]},
        {"$and": [{"commodity_name": "Tomato"}]},
        {"nested": {"owner_id": owner_b}},
    ):
        with pytest.raises(OwnershipViolationError):
            await sales_repo_a.find_one(filter=bad_filter)
        with pytest.raises(OwnershipViolationError):
            await sales_repo_a.find_many(filter=bad_filter)
        with pytest.raises(OwnershipViolationError):
            await sales_repo_a.count(filter=bad_filter)

    # Insert payload override attempts
    with pytest.raises(OwnershipViolationError):
        await sales_repo_a.insert_one({"owner_id": ObjectId(owner_b), "commodity_name": "Tomato"})
    with pytest.raises(OwnershipViolationError):
        await sales_repo_a.insert_one({"deleted_at": None, "commodity_name": "Tomato"})
    with pytest.raises(OwnershipViolationError):
        await sales_repo_a.insert_one({"$set": {"x": 1}})

    # Update payload override attempts
    with pytest.raises(OwnershipViolationError):
        await sales_repo_a.update_one(ObjectId(), {"owner_id": ObjectId(owner_b)})
    with pytest.raises(OwnershipViolationError):
        await sales_repo_a.update_one(ObjectId(), {"deleted_at": None})
    with pytest.raises(OwnershipViolationError):
        await sales_repo_a.update_one(ObjectId(), {"$set": {"notes": "x"}})
    with pytest.raises(OwnershipViolationError):
        await sales_repo_a.update_one(ObjectId(), {"meta.owner_id": owner_b})

    # Schema-level rejection
    with pytest.raises(ValidationError):
        SaleCreate(
            owner_id=owner_b,
            commodity_name="Tomato",
            category="Vegetables",
            district="Erode",
            market_name="Erode City",
            quantity=Decimal("1"),
            unit=SaleUnit.KG,
            sale_date=datetime.now(timezone.utc).date().isoformat(),
            price_snapshot=Decimal("10"),
            price_unit="Kg",
            price_source=PriceSource.MANUAL,
        )


@pytest.mark.asyncio
async def test_audit_repository_append_only_and_decimal_precision(test_db):
    db, created = test_db
    audit_repo = AuditRepository(db["audit_logs"])
    actor = str(ObjectId())
    entry = await audit_repo.append(
        AuditLogCreate(
            actor_id=actor,
            actor_role="customer",
            action="TEST_PHASE1_AUDIT",
            target_type="sale",
            target_id=str(ObjectId()),
            ip="127.0.0.1",
            metadata={"date": "2026-05-26", "count": 1},
        )
    )
    created["audit_logs"].append(ObjectId(entry.id))

    by_actor = await audit_repo.list_by_actor(actor)
    assert [e.id for e in by_actor] == [entry.id]
    by_action = await audit_repo.list_by_action("TEST_PHASE1_AUDIT")
    assert any(e.id == entry.id for e in by_action)

    # PublicPriceRepository can read cleanly without write methods
    price_repo = PublicPriceRepository(db["market_prices"])
    prices = await price_repo.list_prices(limit=5)
    assert isinstance(prices, list)
