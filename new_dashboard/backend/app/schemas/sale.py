"""
Sale Data Model and Pydantic Schemas for HarvestHub New Dashboard.
Enforces strict financial arithmetic, snapshot prices, and commission calculations.
Prevents floating-point drift using Python Decimal with 2 decimal places (ROUND_HALF_UP).
"""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Optional
from pydantic import Field, field_validator, model_validator
from app.schemas.common import (
    MongoBaseModel,
    TimeStampedModel,
    PyObjectId,
    Money,
    validate_money,
)


class SaleStatus(str, Enum):
    """Sale lifecycle status."""
    COMPLETED = "completed"
    PENDING = "pending"
    CANCELLED = "cancelled"


class PaymentStatus(str, Enum):
    """Payment settlement status."""
    PAID = "paid"
    UNPAID = "unpaid"
    PARTIAL = "partial"


class SaleBase(MongoBaseModel):
    """Core attributes of a crop sale transaction."""

    farmerId: PyObjectId = Field(..., description="Referenced Farmer ObjectId")
    productId: PyObjectId = Field(..., description="Referenced Product ObjectId")
    district: str = Field(..., min_length=2, max_length=100, description="Transaction district")
    quantity: Decimal = Field(..., gt=Decimal("0"), description="Quantity sold (must be strictly > 0)")
    unit: str = Field(default="kg", min_length=1, max_length=20, description="Unit of measurement")

    # Snapshot pricing captured at time of sale
    marketPriceAtSale: Money = Field(
        ...,
        description="Snapshot benchmark market price per unit at sale time",
    )
    sellingPrice: Money = Field(
        ...,
        description="Actual agreed selling price per unit",
    )

    @field_validator("sellingPrice", "marketPriceAtSale")
    @classmethod
    def validate_non_negative_prices(cls, v: Money) -> Money:
        """Ensure prices are non-negative."""
        d = validate_money(v)
        if d < Decimal("0.00"):
            raise ValueError("Price cannot be negative")
        return d

    # Financial totals (enforced by model_validator)
    grossAmount: Optional[Money] = Field(
        default=None,
        description="Gross revenue (quantity * sellingPrice)",
    )
    commissionRateAtSale: Decimal = Field(
        default=Decimal("0.00"),
        ge=Decimal("0.00"),
        le=Decimal("100.00"),
        description="Snapshot commission percentage applied (0.00% to 100.00%)",
    )
    commissionAmount: Optional[Money] = Field(
        default=None,
        description="Commission deducted (grossAmount * commissionRate / 100)",
    )
    netAmount: Optional[Money] = Field(
        default=None,
        description="Net farmer payout (grossAmount - commissionAmount)",
    )

    saleDate: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Date and time of sale",
    )
    status: SaleStatus = Field(default=SaleStatus.COMPLETED, description="Sale status")
    paymentStatus: PaymentStatus = Field(default=PaymentStatus.PAID, description="Payment status")
    notes: Optional[str] = Field(default=None, max_length=500, description="Optional sale remarks")

    @model_validator(mode="after")
    def compute_and_enforce_financials(self) -> "SaleBase":
        """
        Enforce strict financial arithmetic:
        1. grossAmount = quantity * sellingPrice
        2. commissionAmount = grossAmount * (commissionRateAtSale / 100)
        3. netAmount = grossAmount - commissionAmount
        Computes missing fields or verifies provided values within 0.02 tolerance.
        """
        # 1. Gross Amount
        computed_gross = (self.quantity * self.sellingPrice).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if self.grossAmount is not None:
            if abs(self.grossAmount - computed_gross) > Decimal("0.02"):
                raise ValueError(
                    f"grossAmount ({self.grossAmount}) does not match quantity * sellingPrice ({computed_gross})"
                )
        else:
            self.grossAmount = computed_gross

        # 2. Commission Amount
        computed_comm = (
            self.grossAmount * (self.commissionRateAtSale / Decimal("100"))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if self.commissionAmount is not None:
            if abs(self.commissionAmount - computed_comm) > Decimal("0.02"):
                raise ValueError(
                    f"commissionAmount ({self.commissionAmount}) does not match expected ({computed_comm})"
                )
        else:
            self.commissionAmount = computed_comm

        # 3. Net Amount
        computed_net = (self.grossAmount - self.commissionAmount).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if self.netAmount is not None:
            if abs(self.netAmount - computed_net) > Decimal("0.02"):
                raise ValueError(
                    f"netAmount ({self.netAmount}) does not match grossAmount - commissionAmount ({computed_net})"
                )
        else:
            self.netAmount = computed_net

        return self


class SaleCreate(SaleBase):
    """Schema for recording a new crop sale."""
    pass


class SaleInDB(SaleBase, TimeStampedModel):
    """Sale document representation stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")


class SaleResponse(SaleBase, TimeStampedModel):
    """Sale representation returned to client APIs."""

    id: str = Field(..., description="Unique sale identifier")
