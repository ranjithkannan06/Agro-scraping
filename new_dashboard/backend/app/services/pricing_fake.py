"""
Deterministic Fake Pricing Service for parallel Phase 3+4 Sales development & tests.
Allows the sales track to run without querying real benchmark price data.
"""
import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Optional, Tuple

from app.services.pricing_interface import PriceQuote, PriceUnit

_KG_FACTORS: Dict[str, Decimal] = {
    "kg": Decimal("1"),
    "quintal": Decimal("100"),
    "ton": Decimal("1000"),
    "tonne": Decimal("1000"),
}

_PIECE_UNITS = frozenset({"piece", "no's", "nos"})

_DEFAULT_FAKE_PRICES: Dict[str, Tuple[Decimal, PriceUnit]] = {
    "tomato": (Decimal("30.00"), PriceUnit.KG),
    "onion": (Decimal("40.00"), PriceUnit.KG),
    "turmeric": (Decimal("14000.00"), PriceUnit.QUINTAL),
    "coconut black": (Decimal("28000.00"), PriceUnit.TONNE),
    "banana": (Decimal("8.00"), PriceUnit.PIECE),
}


def _convert_quantity_to_price_unit(quantity: Decimal, unit: str, price_unit: str) -> Decimal:
    u = unit.strip().lower()
    pu = price_unit.strip().lower()
    if u == pu or (u in _PIECE_UNITS and pu in _PIECE_UNITS):
        return quantity
    if u in _KG_FACTORS and pu in _KG_FACTORS:
        return (quantity * _KG_FACTORS[u]) / _KG_FACTORS[pu]
    raise ValueError(f"Incompatible units: quantity unit '{unit}' vs price unit '{price_unit}'.")


class FakePricingService:
    """Deterministic in-memory PricingService implementation."""

    def __init__(
        self,
        quotes: Optional[Dict[Tuple[str, str, str], Tuple[Decimal, PriceUnit]]] = None,
    ) -> None:
        self._quotes = quotes or {}

    async def lookup(
        self,
        commodity: str,
        district: str,
        market: str,
        date: datetime.date,
    ) -> Optional[PriceQuote]:
        key = (commodity.strip().lower(), district.strip().lower(), market.strip().lower())
        if key in self._quotes:
            price, unit = self._quotes[key]
            return PriceQuote(
                price=price,
                price_unit=unit,
                price_source_date=date,
                fallback_used=False,
                basis="exact_fake_fixture",
            )

        comm_key = commodity.strip().lower()
        if comm_key in _DEFAULT_FAKE_PRICES:
            price, unit = _DEFAULT_FAKE_PRICES[comm_key]
            return PriceQuote(
                price=price,
                price_unit=unit,
                price_source_date=date,
                fallback_used=True,
                basis="commodity_default_fake",
            )

        return None

    def compute_total(
        self,
        quantity: Decimal,
        unit: str,
        price: Decimal,
        price_unit: str,
    ) -> Decimal:
        if quantity <= Decimal("0") or price <= Decimal("0"):
            raise ValueError("quantity and price must be strictly positive.")
        converted_qty = _convert_quantity_to_price_unit(quantity, unit, price_unit)
        return (converted_qty * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
