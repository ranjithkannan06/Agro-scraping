"""
Commission Rule Data Model and Pydantic Schemas for HarvestHub New Dashboard.
Configures dynamic commission rates (percentage or fixed) across categories and districts.
"""
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional
from pydantic import Field, model_validator
from app.schemas.common import MongoBaseModel, TimeStampedModel, PyObjectId


class CommissionType(str, Enum):
    """Commission calculation style."""
    PERCENTAGE = "percentage"
    FIXED = "fixed"


class RuleStatus(str, Enum):
    """Commission rule status."""
    ACTIVE = "active"
    INACTIVE = "inactive"


class CommissionRuleBase(MongoBaseModel):
    """Core attributes of a commission rule."""

    name: str = Field(..., min_length=2, max_length=100, description="Descriptive rule name")
    type: CommissionType = Field(default=CommissionType.PERCENTAGE, description="Rule calculation style")
    rate: Decimal = Field(..., ge=Decimal("0.00"), description="Commission rate value (percentage 0-100 or fixed fee)")
    category: Optional[str] = Field(default=None, description="Optional target produce category")
    district: Optional[str] = Field(default=None, description="Optional target district")
    status: RuleStatus = Field(default=RuleStatus.ACTIVE, description="Rule status")
    effectiveFrom: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Effective start timestamp",
    )
    effectiveTo: Optional[datetime] = Field(
        default=None,
        description="Optional expiration timestamp",
    )

    @model_validator(mode="after")
    def validate_rate_and_dates(self) -> "CommissionRuleBase":
        """Validate percentage rate limits and date consistency."""
        if self.type == CommissionType.PERCENTAGE and self.rate > Decimal("100.00"):
            raise ValueError("Percentage commission rate cannot exceed 100%")
        if self.effectiveTo is not None and self.effectiveTo < self.effectiveFrom:
            raise ValueError("effectiveTo date must be after effectiveFrom date")
        return self


class CommissionRuleCreate(CommissionRuleBase):
    """Schema for creating a new commission rule."""
    pass


class CommissionRuleUpdate(MongoBaseModel):
    """Schema for updating an existing commission rule."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    type: Optional[CommissionType] = None
    rate: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    category: Optional[str] = None
    district: Optional[str] = None
    status: Optional[RuleStatus] = None
    effectiveFrom: Optional[datetime] = None
    effectiveTo: Optional[datetime] = None

    @model_validator(mode="after")
    def validate_update(self) -> "CommissionRuleUpdate":
        if self.type == CommissionType.PERCENTAGE and self.rate is not None and self.rate > Decimal("100.00"):
            raise ValueError("Percentage commission rate cannot exceed 100%")
        if self.effectiveTo is not None and self.effectiveFrom is not None and self.effectiveTo < self.effectiveFrom:
            raise ValueError("effectiveTo date must be after effectiveFrom date")
        return self


class CommissionRuleInDB(CommissionRuleBase, TimeStampedModel):
    """Commission rule document representation stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")


class CommissionRuleResponse(CommissionRuleBase, TimeStampedModel):
    """Commission rule representation returned to client APIs."""

    id: str = Field(..., description="Unique rule identifier")
