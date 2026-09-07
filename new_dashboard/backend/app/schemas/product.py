"""
Product Data Model and Pydantic Schemas for HarvestHub New Dashboard.
Manages agricultural produce catalog, units, categories, and active status.
"""
from enum import Enum
from typing import Optional
from pydantic import Field
from app.schemas.common import MongoBaseModel, TimeStampedModel, PyObjectId


class ProductCategory(str, Enum):
    """Agricultural produce categories."""
    VEGETABLES = "Vegetables"
    FRUITS = "Fruits"
    GRAINS = "Grains"
    PULSES = "Pulses"
    SPICES = "Spices"
    OTHER = "Other"


class ProductStatus(str, Enum):
    """Product catalog status."""
    ACTIVE = "active"
    INACTIVE = "inactive"


class ProductBase(MongoBaseModel):
    """Core attributes for a product."""

    name: str = Field(..., min_length=2, max_length=100, description="Product / Crop name")
    category: ProductCategory = Field(..., description="Crop category")
    unit: str = Field(default="kg", min_length=1, max_length=20, description="Standard unit of measurement (kg, quintal, ton)")
    description: Optional[str] = Field(default=None, max_length=500, description="Optional description")
    status: ProductStatus = Field(default=ProductStatus.ACTIVE, description="Product catalog status")


class ProductCreate(ProductBase):
    """Schema for registering a new product in the catalog."""
    pass


class ProductUpdate(MongoBaseModel):
    """Schema for updating an existing product."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    category: Optional[ProductCategory] = None
    unit: Optional[str] = Field(default=None, min_length=1, max_length=20)
    description: Optional[str] = Field(default=None, max_length=500)
    status: Optional[ProductStatus] = None


class ProductInDB(ProductBase, TimeStampedModel):
    """Product document representation stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")


class ProductResponse(ProductBase, TimeStampedModel):
    """Product representation returned to client APIs."""

    id: str = Field(..., description="Unique product identifier")
