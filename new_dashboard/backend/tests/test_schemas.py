"""
Unit Tests for Pydantic Data Models and Financial Calculations.
Validates:
1. Precision of financial math (Python Decimal + 2-decimal rounding).
2. Auto-computation and mathematical integrity in Sale schema.
3. Strict validation and error handling across all 7 schemas.
4. Redaction of sensitive fields in AuditLog metadata.
5. BSON document transformation utilities.
"""
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import pytest
from bson import ObjectId, Decimal128
from pydantic import ValidationError

from app.schemas import (
    PyObjectId,
    Money,
    validate_money,
    to_bson_decimal,
    from_bson_decimal,
    to_mongo_doc,
    from_mongo_doc,
    FarmerCreate,
    FarmerStatus,
    ProductCreate,
    ProductCategory,
    ProductStatus,
    MarketPriceCreate,
    SaleCreate,
    SaleStatus,
    ExpenseCreate,
    ExpenseCategory,
    CommissionRuleCreate,
    CommissionType,
    RuleStatus,
    AuditLogCreate,
)


def test_money_rounding_half_up():
    """Verify Decimal ROUND_HALF_UP to 2 decimal places."""
    assert validate_money(Decimal("10.555")) == Decimal("10.56")
    assert validate_money(Decimal("10.554")) == Decimal("10.55")
    assert validate_money("123.4") == Decimal("123.40")
    assert validate_money(100) == Decimal("100.00")
    assert validate_money(Decimal128("45.678")) == Decimal("45.68")


def test_farmer_schema_validation():
    """Verify FarmerCreate validation rules."""
    # Valid farmer
    farmer = FarmerCreate(
        name="Ramesh Kumar",
        district="Vellore",
        phone="9876543210",
        email="ramesh@example.com",
    )
    assert farmer.name == "Ramesh Kumar"
    assert farmer.status == FarmerStatus.ACTIVE

    # Reject short name
    with pytest.raises(ValidationError):
        FarmerCreate(name="R", district="Vellore", phone="9876543210")

    # Reject invalid phone
    with pytest.raises(ValidationError):
        FarmerCreate(name="Ramesh Kumar", district="Vellore", phone="123")

    # Reject invalid email
    with pytest.raises(ValidationError):
        FarmerCreate(name="Ramesh Kumar", district="Vellore", phone="9876543210", email="notanemail")


def test_product_schema_validation():
    """Verify ProductCreate validation and category enums."""
    product = ProductCreate(
        name="Organic Tomato",
        category=ProductCategory.VEGETABLES,
        unit="kg",
    )
    assert product.name == "Organic Tomato"
    assert product.category == ProductCategory.VEGETABLES
    assert product.status == ProductStatus.ACTIVE

    # Reject invalid category
    with pytest.raises(ValidationError):
        ProductCreate(name="Organic Tomato", category="InvalidCategory", unit="kg")


def test_market_price_positive_validation():
    """Verify MarketPrice rejects 0 or negative prices."""
    oid = str(ObjectId())
    # Valid price
    mp = MarketPriceCreate(
        district="Madurai",
        productId=oid,
        price=Decimal("45.50"),
        unit="kg",
    )
    assert mp.price == Decimal("45.50")

    # Reject zero price
    with pytest.raises(ValidationError):
        MarketPriceCreate(district="Madurai", productId=oid, price=Decimal("0.00"), unit="kg")

    # Reject negative price
    with pytest.raises(ValidationError):
        MarketPriceCreate(district="Madurai", productId=oid, price=Decimal("-10.00"), unit="kg")


def test_sale_financial_auto_computation():
    """Verify Sale auto-computes gross, commission, and net amounts with Decimal precision."""
    farmer_id = str(ObjectId())
    product_id = str(ObjectId())

    # Quantity: 100.5 kg, Selling Price: 25.00/kg, Commission Rate: 5.00%
    # gross = 100.5 * 25.00 = 2512.50
    # commission = 2512.50 * 5% = 125.625 -> rounded to 125.63
    # net = 2512.50 - 125.63 = 2386.87
    sale = SaleCreate(
        farmerId=farmer_id,
        productId=product_id,
        district="Coimbatore",
        quantity=Decimal("100.5"),
        marketPriceAtSale=Decimal("24.00"),
        sellingPrice=Decimal("25.00"),
        commissionRateAtSale=Decimal("5.00"),
    )
    assert sale.grossAmount == Decimal("2512.50")
    assert sale.commissionAmount == Decimal("125.63")
    assert sale.netAmount == Decimal("2386.87")
    assert sale.netAmount == sale.grossAmount - sale.commissionAmount


def test_sale_rejects_negative_or_inconsistent_values():
    """Verify Sale rejects invalid negative values or inconsistent math."""
    farmer_id = str(ObjectId())
    product_id = str(ObjectId())

    # Reject non-positive quantity
    with pytest.raises(ValidationError):
        SaleCreate(
            farmerId=farmer_id,
            productId=product_id,
            district="Salem",
            quantity=Decimal("0"),
            marketPriceAtSale=Decimal("20.00"),
            sellingPrice=Decimal("20.00"),
        )

    # Reject negative selling price
    with pytest.raises(ValidationError):
        SaleCreate(
            farmerId=farmer_id,
            productId=product_id,
            district="Salem",
            quantity=Decimal("10"),
            marketPriceAtSale=Decimal("20.00"),
            sellingPrice=Decimal("-5.00"),
        )

    # Reject tampered netAmount
    with pytest.raises(ValidationError):
        SaleCreate(
            farmerId=farmer_id,
            productId=product_id,
            district="Salem",
            quantity=Decimal("10"),
            marketPriceAtSale=Decimal("20.00"),
            sellingPrice=Decimal("20.00"),
            commissionRateAtSale=Decimal("0.00"),
            grossAmount=Decimal("200.00"),
            netAmount=Decimal("999.00"),  # Tampered
        )


def test_expense_schema_validation():
    """Verify ExpenseCreate positive amount validation."""
    farmer_id = str(ObjectId())
    exp = ExpenseCreate(
        farmerId=farmer_id,
        category=ExpenseCategory.FERTILIZER,
        description="NPK 50kg bag",
        amount=Decimal("1450.00"),
    )
    assert exp.amount == Decimal("1450.00")

    # Reject zero amount
    with pytest.raises(ValidationError):
        ExpenseCreate(
            farmerId=farmer_id,
            category=ExpenseCategory.FERTILIZER,
            description="NPK",
            amount=Decimal("0.00"),
        )


def test_commission_rule_validation():
    """Verify CommissionRule validation for bounds and date intervals."""
    now = datetime.now(timezone.utc)
    future = now + timedelta(days=30)
    past = now - timedelta(days=5)

    # Valid percentage rule
    rule = CommissionRuleCreate(
        name="Standard Vegetable Commission",
        type=CommissionType.PERCENTAGE,
        rate=Decimal("5.00"),
        effectiveFrom=now,
        effectiveTo=future,
    )
    assert rule.rate == Decimal("5.00")

    # Reject percentage > 100
    with pytest.raises(ValidationError):
        CommissionRuleCreate(
            name="Invalid Rule",
            type=CommissionType.PERCENTAGE,
            rate=Decimal("105.00"),
        )

    # Reject effectiveTo before effectiveFrom
    with pytest.raises(ValidationError):
        CommissionRuleCreate(
            name="Invalid Dates",
            rate=Decimal("5.00"),
            effectiveFrom=now,
            effectiveTo=past,
        )


def test_audit_log_redaction():
    """Verify sensitive fields in audit log metadata are automatically redacted."""
    log = AuditLogCreate(
        actorId="admin_123",
        actorRole="admin",
        action="UPDATE_USER",
        targetType="farmer",
        targetId="farmer_456",
        metadata={
            "field": "password",
            "password": "unhashed_password",
            "user_token": "secret_jwt_token",
            "safe_field": "updated_name",
        },
    )
    assert log.metadata["password"] == "[REDACTED]"
    assert log.metadata["user_token"] == "[REDACTED]"
    assert log.metadata["safe_field"] == "updated_name"


def test_bson_document_helpers():
    """Verify to_mongo_doc and from_mongo_doc conversions."""
    raw_id = str(ObjectId())
    sample = {
        "id": raw_id,
        "name": "Wheat",
        "price": Decimal("32.50"),
        "nested": {"cost": Decimal("10.00")},
    }

    doc = to_mongo_doc(sample)
    assert isinstance(doc["_id"], ObjectId)
    assert str(doc["_id"]) == raw_id
    assert isinstance(doc["price"], Decimal128)
    assert isinstance(doc["nested"]["cost"], Decimal128)

    restored = from_mongo_doc(doc)
    assert restored["id"] == raw_id
    assert restored["price"] == Decimal("32.50")
    assert restored["nested"]["cost"] == Decimal("10.00")
