"""
Sale Data Model and Strict Pydantic v2 Schemas (collection: sales).

Security & precision guarantees:
- Exact Decimal arithmetic converted to/from BSON Decimal128.
- quantity must be > 0 and <= 1,000,000.
- sale_date cannot be in the future (India market day).
- owner_id and deleted_at are forbidden on input payloads (enforced by repository).
- extra fields are strictly forbidden.
"""
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Optional

from pydantic import Field, field_validator, model_validator

from app.schemas.common import (
    ExactDecimal,
    ISO_DATE_REGEX,
    PyObjectId,
    StrictBaseModel,
    StrictTimestampedModel,
    ensure_utc,
)

MAX_SALE_QUANTITY = Decimal("1000000")
MAX_SALE_PRICE = Decimal("10000000")


class SaleUnit(str, Enum):
    """Standardized sale units."""
    KG = "kg"
    QUINTAL = "quintal"
    TONNE = "tonne"
    PIECE = "piece"


class PriceSource(str, Enum):
    """Origin of the price snapshot attached to a sale."""
    SCRAPED = "scraped"
    MANUAL = "manual"


# Explicit MongoDB field projections
SALE_PRIVATE_PROJECTION = {
    "_id": 1,
    "owner_id": 1,
    "commodity_name": 1,
    "category": 1,
    "district": 1,
    "market_name": 1,
    "quantity": 1,
    "unit": 1,
    "sale_date": 1,
    "price_snapshot": 1,
    "price_unit": 1,
    "price_source_date": 1,
    "price_source": 1,
    "total_amount": 1,
    "notes": 1,
    "created_at": 1,
    "updated_at": 1,
}

SALE_PUBLIC_PROJECTION = {
    "_id": 1,
    "commodity_name": 1,
    "category": 1,
    "district": 1,
    "market_name": 1,
    "quantity": 1,
    "unit": 1,
    "sale_date": 1,
    "price_snapshot": 1,
    "price_unit": 1,
    "price_source_date": 1,
    "price_source": 1,
    "total_amount": 1,
    "created_at": 1,
}


def _normalize_sale_date(value: date | datetime | str) -> datetime:
    """Parse sale_date into UTC datetime and reject future dates relative to the current Indian market day."""
    if isinstance(value, str):
        stripped = value.strip()
        if ISO_DATE_REGEX.match(stripped):
            parsed = date.fromisoformat(stripped)
            dt = datetime(parsed.year, parsed.month, parsed.day, tzinfo=timezone.utc)
        else:
            dt = ensure_utc(datetime.fromisoformat(stripped.replace("Z", "+00:00")))
    elif isinstance(value, datetime):
        dt = ensure_utc(value)
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    else:
        raise ValueError(f"Unsupported sale_date type: {type(value).__name__}")

    market_today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    if dt.date() > market_today:
        raise ValueError("sale_date cannot be in the future.")
    return dt


def _normalize_price_source_date(value: Optional[date | datetime | str]) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        stripped = value.strip()
        if not ISO_DATE_REGEX.match(stripped):
            raise ValueError("price_source_date must be formatted as YYYY-MM-DD.")
        date.fromisoformat(stripped)
        return stripped
    raise ValueError(f"Unsupported price_source_date type: {type(value).__name__}")


def compute_sale_total(quantity: Decimal, price_snapshot: Decimal, unit="kg", price_unit="kg") -> Decimal:
    """Compute exact sale total using Decimal multiplication (rounded to 2dp only if >2dp)."""
    weights = {"kg": 1, "quintal": 100, "ton": 1000, "tonne": 1000}
    source, target = unit.lower(), price_unit.lower()
    if source == target or (source == "piece" and target in ("nos", "no's")):
        exact = quantity * price_snapshot
    elif source in weights and target in weights:
        exact = quantity * weights[source] * price_snapshot / weights[target]
    else:
        raise ValueError("Incompatible sale and price units.")
    return exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class SaleCreate(StrictBaseModel):
    """Sale creation payload. owner_id and deleted_at are intentionally absent and forbidden."""

    commodity_name: str = Field(..., min_length=1, max_length=120)
    category: str = Field(..., min_length=1, max_length=80)
    district: str = Field(..., min_length=2, max_length=100)
    market_name: str = Field(..., min_length=1, max_length=120)
    quantity: ExactDecimal = Field(..., gt=Decimal("0"), le=MAX_SALE_QUANTITY)
    unit: SaleUnit
    sale_date: datetime
    price_snapshot: ExactDecimal = Field(..., gt=Decimal("0"), le=MAX_SALE_PRICE)
    price_unit: str = Field(..., min_length=1, max_length=20)
    price_source_date: Optional[str] = Field(default=None, max_length=10)
    price_source: PriceSource
    total_amount: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"))
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("sale_date", mode="before")
    @classmethod
    def validate_sale_date(cls, v: date | datetime | str) -> datetime:
        return _normalize_sale_date(v)

    @field_validator("price_source_date", mode="before")
    @classmethod
    def validate_price_source_date(cls, v: Optional[date | datetime | str]) -> Optional[str]:
        return _normalize_price_source_date(v)

    @model_validator(mode="after")
    def verify_or_compute_total(self) -> "SaleCreate":
        expected = compute_sale_total(self.quantity, self.price_snapshot, self.unit, self.price_unit)
        if expected <= 0:
            raise ValueError("Sale total must be at least 0.01.")
        if self.total_amount is not None:
            if abs(self.total_amount - expected) > Decimal("0.01"):
                raise ValueError(
                    f"total_amount ({self.total_amount}) does not match quantity * price_snapshot ({expected})."
                )
        self.total_amount = expected
        return self


class SaleUpdate(StrictBaseModel):
    """Sale partial update payload. owner_id and deleted_at are intentionally absent and forbidden."""

    commodity_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    category: Optional[str] = Field(default=None, min_length=1, max_length=80)
    district: Optional[str] = Field(default=None, min_length=2, max_length=100)
    market_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    quantity: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"), le=MAX_SALE_QUANTITY)
    unit: Optional[SaleUnit] = None
    sale_date: Optional[datetime] = None
    price_snapshot: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"), le=MAX_SALE_PRICE)
    price_unit: Optional[str] = Field(default=None, min_length=1, max_length=20)
    price_source_date: Optional[str] = Field(default=None, max_length=10)
    price_source: Optional[PriceSource] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("sale_date", mode="before")
    @classmethod
    def validate_sale_date(cls, v: Optional[date | datetime | str]) -> Optional[datetime]:
        return _normalize_sale_date(v) if v is not None else None

    @field_validator("price_source_date", mode="before")
    @classmethod
    def validate_price_source_date(cls, v: Optional[date | datetime | str]) -> Optional[str]:
        return _normalize_price_source_date(v)


class SaleInDB(StrictTimestampedModel):
    """Full sale document stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    owner_id: PyObjectId
    commodity_name: str = Field(..., min_length=1, max_length=120)
    category: str = Field(..., min_length=1, max_length=80)
    district: str = Field(..., min_length=2, max_length=100)
    market_name: str = Field(..., min_length=1, max_length=120)
    quantity: ExactDecimal = Field(..., gt=Decimal("0"), le=MAX_SALE_QUANTITY)
    unit: SaleUnit
    sale_date: datetime
    price_snapshot: ExactDecimal = Field(..., gt=Decimal("0"), le=MAX_SALE_PRICE)
    price_unit: str = Field(..., min_length=1, max_length=20)
    price_source_date: Optional[str] = Field(default=None, max_length=10)
    price_source: PriceSource
    total_amount: ExactDecimal = Field(..., gt=Decimal("0"))
    notes: Optional[str] = Field(default=None, max_length=500)
    deleted_at: Optional[datetime] = Field(default=None)

    @field_validator("sale_date")
    @classmethod
    def validate_sale_date_utc(cls, v: datetime) -> datetime:
        return ensure_utc(v)

    @field_validator("deleted_at")
    @classmethod
    def validate_deleted_at(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(v) if v is not None else None


class SalePublicResponse(StrictBaseModel):
    """Public/anonymized sale summary — excludes owner_id, notes, and deleted_at."""

    id: str = Field(..., min_length=24, max_length=24)
    commodity_name: str
    category: str
    district: str
    market_name: str
    quantity: ExactDecimal
    unit: SaleUnit
    sale_date: datetime
    price_snapshot: ExactDecimal
    price_unit: str
    price_source_date: Optional[str] = None
    price_source: PriceSource
    total_amount: ExactDecimal
    created_at: datetime


class SalePrivateResponse(StrictBaseModel):
    """Owner's private sale record — excludes deleted_at."""

    id: str = Field(..., min_length=24, max_length=24)
    owner_id: str = Field(..., min_length=24, max_length=24)
    commodity_name: str
    category: str
    district: str
    market_name: str
    quantity: ExactDecimal
    unit: SaleUnit
    sale_date: datetime
    price_snapshot: ExactDecimal
    price_unit: str
    price_source_date: Optional[str] = None
    price_source: PriceSource
    total_amount: ExactDecimal
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime
