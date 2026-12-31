"""
Unit Tests for Phase 1 Strict Pydantic v2 Schemas and BSON Decimal128 Helpers.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from bson import Decimal128, ObjectId
from pydantic import ValidationError

from app.schemas import (
    MAX_SALE_QUANTITY,
    MAX_USER_AGENT_LENGTH,
    AdminUserView,
    AuditLogCreate,
    MarketPriceInDB,
    PreferredLanguage,
    PriceSource,
    ProfileCreate,
    ProfileInDB,
    ProfilePrivateResponse,
    ProfilePublicResponse,
    ProfileUpdate,
    RefreshTokenCreate,
    RefreshTokenPublicResponse,
    SaleCreate,
    SalePrivateResponse,
    SalePublicResponse,
    SaleUnit,
    SaleUpdate,
    UserCreate,
    UserInDB,
    UserPrivateResponse,
    UserPublicResponse,
    UserRole,
    from_mongo_doc,
    normalize_market_price_unit,
    to_mongo_doc,
    validate_money,
)


def test_money_rounding_half_up():
    assert validate_money(Decimal("10.555")) == Decimal("10.56")
    assert validate_money(Decimal("10.554")) == Decimal("10.55")
    assert validate_money("123.4") == Decimal("123.40")
    assert validate_money(Decimal128("45.678")) == Decimal("45.68")


def test_user_schemas_and_no_password_hash_leak():
    user = UserCreate(email="  Ramesh@Example.COM ", password_hash="argon2id$stub")
    assert user.email == "ramesh@example.com"
    assert user.role == UserRole.CUSTOMER

    # extra fields rejected
    with pytest.raises(ValidationError):
        UserCreate(email="a@example.com", password_hash="h", extra_field="nope")

    # Response models never declare password_hash
    for model_cls in (UserPublicResponse, UserPrivateResponse, AdminUserView):
        assert "password_hash" not in model_cls.model_fields

    # AdminUserView only exposes masked email and masked phone
    assert "email" not in AdminUserView.model_fields
    assert "phone" not in AdminUserView.model_fields
    assert "phone_enc" not in AdminUserView.model_fields
    assert "email_masked" in AdminUserView.model_fields
    assert "phone_masked" in AdminUserView.model_fields

    # UserInDB enforces lowercase email and non-negative failed_login_count
    oid = str(ObjectId())
    in_db = UserInDB(_id=oid, email="  UPPER@Test.Org ", password_hash="hash")
    assert in_db.email == "upper@test.org"
    assert in_db.failed_login_count == 0
    assert in_db.deleted_at is None
    with pytest.raises(ValidationError):
        UserInDB(_id=oid, email="a@test.org", password_hash="hash", failed_login_count=-1)


def test_profile_schemas_validation_and_secret_exclusion():
    prof = ProfileCreate(
        full_name="Ramesh Kumar",
        phone="+91 98765 43210",
        village="Pavoorchatram",
        district="Tenkasi",
        land_acres=Decimal("2.5"),
        preferred_language=PreferredLanguage.TA,
        consent_version="1.0",
    )
    assert prof.phone == "919876543210"
    assert prof.preferred_language == PreferredLanguage.TA

    # owner_id and unknown fields forbidden in create/update
    with pytest.raises(ValidationError):
        ProfileCreate(
            owner_id=str(ObjectId()),
            full_name="Ramesh Kumar",
            phone="9876543210",
            district="Tenkasi",
            consent_version="1.0",
        )
    with pytest.raises(ValidationError):
        ProfileUpdate(owner_id=str(ObjectId()))

    # Land acres must be > 0 and finite
    with pytest.raises(ValidationError):
        ProfileCreate(
            full_name="Ramesh Kumar",
            phone="9876543210",
            district="Tenkasi",
            land_acres=Decimal("0"),
            consent_version="1.0",
        )

    # Response models never expose phone_enc or phone_bidx
    for model_cls in (ProfilePublicResponse, ProfilePrivateResponse):
        assert "phone_enc" not in model_cls.model_fields
        assert "phone_bidx" not in model_cls.model_fields
    assert "phone" not in ProfilePublicResponse.model_fields

    # ProfileInDB rejects unencrypted phone token
    with pytest.raises(ValidationError):
        ProfileInDB(
            owner_id=str(ObjectId()),
            full_name="Ramesh",
            phone_enc="9876543210",
            phone_bidx="a" * 64,
            district="Tenkasi",
            consent_version="1.0",
        )


def test_sale_schemas_validation_and_exact_decimal():
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    sale = SaleCreate(
        commodity_name="Tomato",
        category="Vegetables",
        district="Tenkasi",
        market_name="Pavoorchatram",
        quantity=Decimal("2.3"),
        unit=SaleUnit.KG,
        sale_date=today.isoformat(),
        price_snapshot=Decimal("30.00"),
        price_unit="Kg",
        price_source_date="2026-05-26",
        price_source=PriceSource.SCRAPED,
        notes="Morning harvest lot",
    )
    assert sale.total_amount == Decimal("69.00")

    # owner_id forbidden
    with pytest.raises(ValidationError):
        SaleCreate(
            owner_id=str(ObjectId()),
            commodity_name="Tomato",
            category="Vegetables",
            district="Tenkasi",
            market_name="Pavoorchatram",
            quantity=Decimal("10"),
            unit=SaleUnit.KG,
            sale_date=today.isoformat(),
            price_snapshot=Decimal("30"),
            price_unit="Kg",
            price_source=PriceSource.MANUAL,
        )
    with pytest.raises(ValidationError):
        SaleUpdate(owner_id=str(ObjectId()))

    # Future sale_date rejected
    tomorrow = (today + timedelta(days=1)).isoformat()
    with pytest.raises(ValidationError):
        SaleCreate(
            commodity_name="Tomato",
            category="Vegetables",
            district="Tenkasi",
            market_name="Pavoorchatram",
            quantity=Decimal("10"),
            unit=SaleUnit.KG,
            sale_date=tomorrow,
            price_snapshot=Decimal("30"),
            price_unit="Kg",
            price_source=PriceSource.MANUAL,
        )

    # quantity <= 0 or above sane max rejected
    for bad_qty in (Decimal("0"), Decimal("-1"), MAX_SALE_QUANTITY + Decimal("1"), Decimal("NaN")):
        with pytest.raises(ValidationError):
            SaleCreate(
                commodity_name="Tomato",
                category="Vegetables",
                district="Tenkasi",
                market_name="Pavoorchatram",
                quantity=bad_qty,
                unit=SaleUnit.KG,
                sale_date=today.isoformat(),
                price_snapshot=Decimal("30"),
                price_unit="Kg",
                price_source=PriceSource.MANUAL,
            )

    # notes > 500 chars rejected
    with pytest.raises(ValidationError):
        SaleCreate(
            commodity_name="Tomato",
            category="Vegetables",
            district="Tenkasi",
            market_name="Pavoorchatram",
            quantity=Decimal("10"),
            unit=SaleUnit.KG,
            sale_date=today.isoformat(),
            price_snapshot=Decimal("30"),
            price_unit="Kg",
            price_source=PriceSource.MANUAL,
            notes="x" * 501,
        )

    # Invalid total_amount rejected
    with pytest.raises(ValidationError):
        SaleCreate(
            commodity_name="Tomato",
            category="Vegetables",
            district="Tenkasi",
            market_name="Pavoorchatram",
            quantity=Decimal("10"),
            unit=SaleUnit.KG,
            sale_date=today.isoformat(),
            price_snapshot=Decimal("30"),
            price_unit="Kg",
            price_source=PriceSource.MANUAL,
            total_amount=Decimal("999.00"),
        )

    assert "owner_id" not in SalePublicResponse.model_fields
    assert "deleted_at" not in SalePublicResponse.model_fields
    assert "deleted_at" not in SalePrivateResponse.model_fields


def test_refresh_token_truncation_and_no_hash_exposure():
    long_ua = "Mozilla/5.0 " + ("X" * 400)
    rt = RefreshTokenCreate(
        user_id=str(ObjectId()),
        token_hash="a" * 64,
        family_id="family_" + ("b" * 24),
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        user_agent=long_ua,
    )
    assert rt.user_agent is not None
    assert len(rt.user_agent) == MAX_USER_AGENT_LENGTH
    assert "token_hash" not in RefreshTokenPublicResponse.model_fields


def test_audit_log_rejects_pii_and_allows_iso_dates_and_masked_email():
    ok = AuditLogCreate(
        actor_id=str(ObjectId()),
        actor_role="customer",
        action="SALE_CREATED",
        target_type="sale",
        target_id=str(ObjectId()),
        ip="127.0.0.1",
        user_agent="TestClient/1.0",
        metadata={"sale_date": "2026-05-26", "commodity": "Tomato", "email_masked": "r***@gmail.com"},
    )
    assert ok.metadata["sale_date"] == "2026-05-26"
    assert ok.metadata["email_masked"] == "r***@gmail.com"

    # Reject unmasked email stored under email_masked
    with pytest.raises(ValidationError):
        AuditLogCreate(
            actor_id="sys",
            actor_role="system",
            action="TEST_ACTION",
            target_type="user",
            metadata={"email_masked": "ramesh@gmail.com"},
        )

    # Reject forbidden PII/secret keys
    for bad_meta in (
        {"password": "abc"},
        {"phone": "x"},
        {"phone_enc": "x"},
        {"email": "hidden"},
        {"nested": {"api_key": "123"}},
    ):
        with pytest.raises(ValidationError):
            AuditLogCreate(
                actor_id="sys",
                actor_role="system",
                action="TEST_ACTION",
                target_type="user",
                metadata=bad_meta,
            )

    # Reject PII-like values even under benign keys
    for bad_value in ("ramesh@gmail.com", "9876543210", "+91 98765 43210"):
        with pytest.raises(ValidationError):
            AuditLogCreate(
                actor_id="sys",
                actor_role="system",
                action="TEST_ACTION",
                target_type="user",
                metadata={"note": bad_value},
            )


def test_market_price_schema_matches_scraped_docs():
    doc = MarketPriceInDB(
        _id=str(ObjectId()),
        market_name="Pavoorchatram",
        commodity_name="Tomato",
        date_scraped="2026-05-26",
        category="Vegetables",
        district="Tenkasi",
        price=30,
        price_min=None,
        price_max=None,
        price_modal=30,
        unit="Kg",
        variety="",
        scraped_at=datetime(2026, 5, 26, 14, 21, 31, tzinfo=timezone.utc),
        source_url="https://vayalagro.com/example",
    )
    assert doc.price == Decimal("30")
    assert normalize_market_price_unit("Kg") == "kg"
    assert normalize_market_price_unit("Ton") == "tonne"
    assert normalize_market_price_unit("No's") == "piece"
    assert normalize_market_price_unit("Quintal") == "quintal"


def test_bson_decimal128_exact_round_trip():
    raw_id = str(ObjectId())
    qty = Decimal("2.3")
    price = Decimal("33.333")
    sample = {"id": raw_id, "quantity": qty, "price_snapshot": price, "exact_total": qty * price}
    mongo_doc = to_mongo_doc(sample)
    assert isinstance(mongo_doc["_id"], ObjectId)
    assert isinstance(mongo_doc["quantity"], Decimal128)
    assert isinstance(mongo_doc["price_snapshot"], Decimal128)
    assert isinstance(mongo_doc["exact_total"], Decimal128)

    restored = from_mongo_doc(mongo_doc)
    assert restored["id"] == raw_id
    assert restored["quantity"] == Decimal("2.3")
    assert restored["price_snapshot"] == Decimal("33.333")
    assert restored["exact_total"] == Decimal("76.6659")
