"""
Expense Data Model and Pydantic Schemas for HarvestHub New Dashboard.
Tracks operational farming expenses (seeds, fertilizer, labour, etc.) with strict Decimal arithmetic.
"""
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional
from pydantic import Field, field_validator
from app.schemas.common import (
    MongoBaseModel,
    TimeStampedModel,
    PyObjectId,
    Money,
    validate_money,
)


class ExpenseCategory(str, Enum):
    """Farming expense categories."""
    SEEDS = "Seeds"
    FERTILIZER = "Fertilizer"
    PESTICIDES = "Pesticides"
    LABOUR = "Labour"
    MACHINERY = "Machinery"
    IRRIGATION = "Irrigation"
    TRANSPORT = "Transport"
    OTHER = "Other"


class ExpenseBase(MongoBaseModel):
    """Core attributes of a farm expense record."""

    farmerId: PyObjectId = Field(..., description="Referenced Farmer ObjectId")
    category: ExpenseCategory = Field(..., description="Category of the expense")
    description: str = Field(..., min_length=1, max_length=255, description="Brief description of the expenditure")
    amount: Money = Field(..., description="Expense amount in currency units (must be > 0)")
    expenseDate: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Date and time when expense was incurred",
    )
    receiptUrl: Optional[str] = Field(default=None, max_length=500, description="Optional receipt image or document URL")

    @field_validator("amount")
    @classmethod
    def validate_positive_amount(cls, v: Money) -> Money:
        """Ensure expense amount is strictly greater than 0."""
        d = validate_money(v)
        if d <= Decimal("0.00"):
            raise ValueError("Expense amount must be strictly greater than 0")
        return d


class ExpenseCreate(ExpenseBase):
    """Schema for recording a new farm expense."""
    pass


class ExpenseUpdate(MongoBaseModel):
    """Schema for modifying an existing expense."""

    category: Optional[ExpenseCategory] = None
    description: Optional[str] = Field(default=None, min_length=1, max_length=255)
    amount: Optional[Money] = None
    expenseDate: Optional[datetime] = None
    receiptUrl: Optional[str] = None

    @field_validator("amount")
    @classmethod
    def validate_positive_amount_if_present(cls, v: Optional[Money]) -> Optional[Money]:
        if v is None:
            return None
        d = validate_money(v)
        if d <= Decimal("0.00"):
            raise ValueError("Expense amount must be strictly greater than 0")
        return d


class ExpenseInDB(ExpenseBase, TimeStampedModel):
    """Expense document representation stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")


class ExpenseResponse(ExpenseBase, TimeStampedModel):
    """Expense representation returned to client APIs."""

    id: str = Field(..., description="Unique expense identifier")
