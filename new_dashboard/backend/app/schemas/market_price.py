"""
Market Price Data Model aligned with real scraped documents (collection: market_prices).

Verified against live harvesthub.market_prices and data_backup/market_prices.json (10,165 docs):
- Always present: commodity_name, category, district, market_name, price (int > 0),
  unit ('Kg' | 'Ton' | "No's" | 'Quintal'), date_scraped ('YYYY-MM-DD'), scraped_at, source_url.
- Newer docs (7,015/10,165) also include: price_min (null), price_max (null), price_modal (int == price), variety ("").
- Read-only via PublicPriceRepository; never written from the customer-facing layer.
"""
from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import Field, field_validator

from app.schemas.common import ExactDecimal, ISO_DATE_REGEX, PyObjectId, StrictBaseModel, ensure_utc

MARKET_PRICE_UNIT_MAP = {
    "kg": "kg",
    "quintal": "quintal",
    "ton": "tonne",
    "tonne": "tonne",
    "no's": "piece",
    "nos": "piece",
    "piece": "piece",
}

MARKET_PRICE_PUBLIC_PROJECTION = {
    "_id": 1,
    "commodity_name": 1,
    "category": 1,
    "district": 1,
    "market_name": 1,
    "price": 1,
    "price_min": 1,
    "price_max": 1,
    "price_modal": 1,
    "unit": 1,
    "variety": 1,
    "date_scraped": 1,
    "scraped_at": 1,
    "source_url": 1,
}


def normalize_market_price_unit(raw_unit: str) -> Optional[str]:
    """Map scraped unit strings (e.g. 'Kg', 'Ton', \"No's\", 'Quintal') to SaleUnit values."""
    if not isinstance(raw_unit, str):
        return None
    return MARKET_PRICE_UNIT_MAP.get(raw_unit.strip().lower())


class MarketPriceInDB(StrictBaseModel):
    """Scraped market price document representation."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    commodity_name: str = Field(..., min_length=1, max_length=120)
    category: str = Field(..., min_length=1, max_length=80)
    district: str = Field(..., min_length=2, max_length=100)
    market_name: str = Field(..., min_length=1, max_length=120)
    price: ExactDecimal = Field(..., gt=Decimal("0"))
    price_min: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"))
    price_max: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"))
    price_modal: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"))
    unit: str = Field(..., min_length=1, max_length=20)
    variety: Optional[str] = Field(default=None, max_length=100)
    date_scraped: str = Field(..., min_length=10, max_length=10)
    scraped_at: Optional[datetime] = Field(default=None)
    source_url: Optional[str] = Field(default=None, max_length=500)

    @field_validator("date_scraped")
    @classmethod
    def validate_date_scraped(cls, v: str) -> str:
        if not ISO_DATE_REGEX.match(v):
            raise ValueError("date_scraped must be formatted as YYYY-MM-DD.")
        return v

    @field_validator("scraped_at")
    @classmethod
    def validate_scraped_at(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(v) if v is not None else None


class MarketPricePublicResponse(StrictBaseModel):
    """Public read-only market price response."""

    id: str = Field(..., min_length=24, max_length=24)
    commodity_name: str
    category: str
    district: str
    market_name: str
    price: ExactDecimal
    price_min: Optional[ExactDecimal] = None
    price_max: Optional[ExactDecimal] = None
    price_modal: Optional[ExactDecimal] = None
    unit: str
    variety: Optional[str] = None
    date_scraped: str
    scraped_at: Optional[datetime] = None
    source_url: Optional[str] = None
