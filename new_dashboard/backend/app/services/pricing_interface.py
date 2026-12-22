"""
Shared Pricing Service Interface (Frozen Contract for Phases 3 & 4).

Defines:
- PriceUnit (string enum — canonical values; exact mapping from raw scraped units TBD pending Phase 3 data inspection)
- PriceQuote dataclass
- PricingService Protocol (async lookup + exact Decimal compute_total)
"""
import datetime
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Optional, Protocol, runtime_checkable


class PriceUnit(str, Enum):
    """
    Canonical pricing units.
    TBD pending Phase 3 data inspection of raw scraped market price unit normalization
    (source data currently uses 'Kg', 'Quintal', 'Ton', and \"No's\").
    """

    KG = "kg"
    QUINTAL = "quintal"
    TONNE = "tonne"
    PIECE = "piece"


@dataclass(frozen=True)
class PriceQuote:
    """Immutable market price quote returned by a PricingService lookup."""

    price: Decimal
    price_unit: PriceUnit | str
    price_source_date: datetime.date
    fallback_used: bool
    basis: str


@runtime_checkable
class PricingService(Protocol):
    """Shared pricing contract consumed by sales and price endpoints."""

    async def lookup(
        self,
        commodity: str,
        district: str,
        market: str,
        date: datetime.date,
    ) -> Optional[PriceQuote]:
        """Look up benchmark price for commodity/district/market on or near target date."""
        ...

    def compute_total(
        self,
        quantity: Decimal,
        unit: str,
        price: Decimal,
        price_unit: str,
    ) -> Decimal:
        """Compute total monetary amount using exact Decimal arithmetic across compatible units."""
        ...
