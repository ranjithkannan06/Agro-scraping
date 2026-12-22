"""
User Data Model and Strict Pydantic v2 Schemas (collection: users).

Security guarantees:
- email is always trimmed and lowercased.
- password_hash is stored as a field only in UserInDB (optional for pending invited admins).
- token_version enables immediate revocation of issued access tokens on password/role changes.
- Public, Private, and Admin response models NEVER expose password_hash.
- AdminUserView exposes masked email and masked phone values only.
"""
from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import Field, field_validator

from app.schemas.common import (
    PyObjectId,
    StrictBaseModel,
    StrictTimestampedModel,
    ensure_utc,
    normalize_email,
)


class UserRole(str, Enum):
    """Platform RBAC roles."""
    CUSTOMER = "customer"
    ADMIN = "admin"
    SUPER_ADMIN = "super_admin"


# Explicit MongoDB field projections
USER_PUBLIC_PROJECTION = {
    "_id": 1,
    "email": 1,
    "role": 1,
    "is_active": 1,
    "email_verified": 1,
    "created_at": 1,
}

USER_PRIVATE_PROJECTION = {
    "_id": 1,
    "email": 1,
    "role": 1,
    "is_active": 1,
    "email_verified": 1,
    "locked_until": 1,
    "token_version": 1,
    "created_at": 1,
    "updated_at": 1,
}

USER_ADMIN_PROJECTION = {
    "_id": 1,
    "email": 1,
    "role": 1,
    "is_active": 1,
    "email_verified": 1,
    "failed_login_count": 1,
    "locked_until": 1,
    "created_at": 1,
    "updated_at": 1,
    "deleted_at": 1,
}

USER_AUTH_PROJECTION = {
    "_id": 1,
    "email": 1,
    "password_hash": 1,
    "role": 1,
    "is_active": 1,
    "email_verified": 1,
    "failed_login_count": 1,
    "locked_until": 1,
    "token_version": 1,
    "created_at": 1,
    "updated_at": 1,
    "deleted_at": 1,
}


class UserCreate(StrictBaseModel):
    """Internal creation schema (role defaults to customer)."""

    email: str = Field(..., min_length=5, max_length=254)
    password_hash: str = Field(..., min_length=1, max_length=255)
    role: UserRole = Field(default=UserRole.CUSTOMER)

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return normalize_email(v)


class UserInDB(StrictTimestampedModel):
    """Full user document representation in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    email: str = Field(..., min_length=5, max_length=254)
    password_hash: Optional[str] = Field(default=None, min_length=1, max_length=255)
    role: UserRole = Field(default=UserRole.CUSTOMER)
    is_active: bool = Field(default=True)
    email_verified: bool = Field(default=False)
    failed_login_count: int = Field(default=0, ge=0, le=1000)
    locked_until: Optional[datetime] = Field(default=None)
    token_version: int = Field(default=0, ge=0)
    deleted_at: Optional[datetime] = Field(default=None)

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return normalize_email(v)

    @field_validator("locked_until", "deleted_at")
    @classmethod
    def validate_optional_utc(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(v) if v is not None else None


class UserPublicResponse(StrictBaseModel):
    """Minimal user view — never includes password_hash or security counters."""

    id: str = Field(..., min_length=24, max_length=24)
    email: str = Field(..., min_length=5, max_length=254)
    role: UserRole
    is_active: bool
    email_verified: bool
    created_at: datetime


class UserPrivateResponse(StrictBaseModel):
    """Authenticated owner's self view — never includes password_hash."""

    id: str = Field(..., min_length=24, max_length=24)
    email: str = Field(..., min_length=5, max_length=254)
    role: UserRole
    is_active: bool
    email_verified: bool
    locked_until: Optional[datetime] = None
    token_version: int = Field(default=0, ge=0)
    created_at: datetime
    updated_at: datetime


class AdminUserView(StrictBaseModel):
    """Admin user listing view — strictly masked email and phone, never raw PII or password_hash."""

    id: str = Field(..., min_length=24, max_length=24)
    email_masked: str = Field(..., min_length=5, max_length=260)
    phone_masked: Optional[str] = Field(default=None, max_length=20)
    role: UserRole
    is_active: bool
    email_verified: bool
    failed_login_count: int = Field(..., ge=0)
    locked_until: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None
