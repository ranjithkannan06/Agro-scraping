"""
Farmer Data Model and Pydantic Schemas for HarvestHub New Dashboard.
Manages farmer profile, contact information, district, and Firebase UID linkage.
"""
from enum import Enum
from typing import Optional
from pydantic import Field
from app.schemas.common import MongoBaseModel, TimeStampedModel, PyObjectId

EMAIL_REGEX = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"


class FarmerStatus(str, Enum):
    """Farmer account status."""
    ACTIVE = "active"
    INACTIVE = "inactive"
    PENDING = "pending"


class FarmerBase(MongoBaseModel):
    """Core attributes for a farmer."""

    name: str = Field(..., min_length=2, max_length=100, description="Full name of the farmer")
    district: str = Field(..., min_length=2, max_length=100, description="District location")
    address: Optional[str] = Field(default=None, max_length=255, description="Street / Village address")
    phone: str = Field(
        ...,
        pattern=r"^\+?[0-9]{10,15}$",
        description="Contact phone number (10 to 15 digits, optional + prefix)",
    )
    email: Optional[str] = Field(default=None, pattern=EMAIL_REGEX, description="Optional email address")
    status: FarmerStatus = Field(default=FarmerStatus.ACTIVE, description="Account status")


class FarmerCreate(FarmerBase):
    """Schema for creating a new farmer record."""

    firebaseUid: Optional[str] = Field(
        default=None,
        description="Optional Firebase Authentication UID (linked upon auth setup)",
    )


class FarmerUpdate(MongoBaseModel):
    """Schema for updating farmer details."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    district: Optional[str] = Field(default=None, min_length=2, max_length=100)
    address: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, pattern=r"^\+?[0-9]{10,15}$")
    email: Optional[str] = Field(default=None, pattern=EMAIL_REGEX)
    status: Optional[FarmerStatus] = None
    firebaseUid: Optional[str] = None


class FarmerInDB(FarmerBase, TimeStampedModel):
    """Farmer document representation as stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    firebaseUid: Optional[str] = Field(default=None)


class FarmerResponse(FarmerBase, TimeStampedModel):
    """Farmer representation returned to client APIs."""

    id: str = Field(..., description="Unique farmer MongoDB identifier")
    firebaseUid: Optional[str] = None
