"""
Single-Use Hashed Token Schemas (collections: email_verification_tokens, password_reset_tokens).

Security guarantees:
- Raw tokens are NEVER stored; only 64-hex SHA-256 token_hash is persisted.
- Single-use enforcement via used_at timestamp.
- Automatic expiration via TTL index on expires_at (expireAfterSeconds=0).
"""
from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import Field, field_validator

from app.schemas.common import PyObjectId, StrictBaseModel, ensure_utc, utc_now


class PasswordTokenPurpose(str, Enum):
    """Purpose discriminator for password_reset_tokens."""
    PASSWORD_RESET = "password_reset"
    ADMIN_INVITE = "admin_invite"


EMAIL_VERIFICATION_PROJECTION = {
    "_id": 1,
    "user_id": 1,
    "token_hash": 1,
    "expires_at": 1,
    "used_at": 1,
    "created_at": 1,
}

PASSWORD_RESET_PROJECTION = {
    "_id": 1,
    "user_id": 1,
    "token_hash": 1,
    "purpose": 1,
    "expires_at": 1,
    "used_at": 1,
    "created_at": 1,
}


class EmailVerificationTokenCreate(StrictBaseModel):
    """Creation schema for single-use 24h email verification token."""

    user_id: PyObjectId
    token_hash: str = Field(..., min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def validate_expires_at(cls, v: datetime) -> datetime:
        return ensure_utc(v)


class EmailVerificationTokenInDB(StrictBaseModel):
    """Stored email verification token document."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    user_id: PyObjectId
    token_hash: str = Field(..., min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    expires_at: datetime
    used_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("expires_at", "created_at")
    @classmethod
    def validate_utc(cls, v: datetime) -> datetime:
        return ensure_utc(v)

    @field_validator("used_at")
    @classmethod
    def validate_used_at(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(v) if v is not None else None


class PasswordResetTokenCreate(StrictBaseModel):
    """Creation schema for single-use password reset (1h) or admin invite (48h) token."""

    user_id: PyObjectId
    token_hash: str = Field(..., min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    purpose: PasswordTokenPurpose = Field(default=PasswordTokenPurpose.PASSWORD_RESET)
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def validate_expires_at(cls, v: datetime) -> datetime:
        return ensure_utc(v)


class PasswordResetTokenInDB(StrictBaseModel):
    """Stored password reset / admin invite token document."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    user_id: PyObjectId
    token_hash: str = Field(..., min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    purpose: PasswordTokenPurpose = Field(default=PasswordTokenPurpose.PASSWORD_RESET)
    expires_at: datetime
    used_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("expires_at", "created_at")
    @classmethod
    def validate_utc(cls, v: datetime) -> datetime:
        return ensure_utc(v)

    @field_validator("used_at")
    @classmethod
    def validate_used_at(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(v) if v is not None else None
