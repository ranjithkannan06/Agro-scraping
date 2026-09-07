"""
Market Price Data Model and Pydantic Schemas for HarvestHub New Dashboard.
Designed as an append-only historical timeseries of benchmark market prices by district and crop.
"""
from datetime import datetime, timezone, date
from typing import Optional, Union
from pydantic import Field, field_validator
from app.schemas.common import MongoBaseModel, PyObjectId, Money, validate_money


class MarketPriceBase(MongoBaseModel):
    """Core attributes for a market price observation."""

    district: str = Field(..., min_length=2, max_length=100, description="District market location")
    productId: PyObjectId = Field(..., description="Referenced Product ObjectId")
    productName: Optional[str] = Field(default=None, description="Denormalized product name for fast reads")
    price: Money = Field(..., description="Benchmark market price per unit (must be > 0)")
    unit: str = Field(default="kg", min_length=1, max_length=20, description="Unit of measurement")
    priceDate: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Date and time of the price recording",
    )
    source: str = Field(
        default="manual",
        max_length=50,
        description="Data origin (e.g. 'manual', 'mandi_api', 'agmarknet')",
    )
    recordedBy: Optional[str] = Field(default=None, description="User or system actor who recorded price")

    @field_validator("price")
    @classmethod
    def validate_positive_price(cls, v: Money) -> Money:
        """Enforce strictly positive price."""
        d = validate_money(v)
        if d <= 0:
            raise ValueError("Market price must be strictly greater than 0")
        return d


class MarketPriceCreate(MarketPriceBase):
    """Schema for recording a new market price entry (append-only)."""
    pass


class MarketPriceInDB(MarketPriceBase):
    """Market price document representation stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    createdAt: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MarketPriceResponse(MarketPriceBase):
    """Market price representation returned to client APIs."""

    id: str = Field(..., description="Unique market price record identifier")
    createdAt: datetime
