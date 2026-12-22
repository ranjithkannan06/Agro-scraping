"""
Refresh Token Data Model and Strict Pydantic v2 Schemas (collection: refresh_tokens).

token_hash is NEVER exposed in any response model.
family_id groups rotated refresh tokens so reuse triggers full-family revocation.
user_agent is truncated to 256 characters.
"""
from datetime import datetime
from typing import Optional

from pydantic import Field, field_validator

from app.schemas.common import PyObjectId, StrictBaseModel, ensure_utc, utc_now

MAX_USER_AGENT_LENGTH = 256

REFRESH_TOKEN_PUBLIC_PROJECTION = {
    "_id": 1,
    "user_id": 1,
    "family_id": 1,
    "expires_at": 1,
    "revoked_at": 1,
    "created_at": 1,
    "user_agent": 1,
}

REFRESH_TOKEN_AUTH_PROJECTION = {
    "_id": 1,
    "user_id": 1,
    "token_hash": 1,
    "family_id": 1,
    "expires_at": 1,
    "revoked_at": 1,
    "replaced_by": 1,
    "created_at": 1,
    "user_agent": 1,
}


def _truncate_user_agent(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("user_agent must be a string.")
    cleaned = value.strip()
    return cleaned[:MAX_USER_AGENT_LENGTH] if cleaned else None


class RefreshTokenCreate(StrictBaseModel):
    """Creation schema for storing a hashed refresh token."""

    user_id: PyObjectId
    token_hash: str = Field(..., min_length=64, max_length=128)
    family_id: str = Field(..., min_length=16, max_length=128)
    expires_at: datetime
    user_agent: Optional[str] = Field(default=None)

    @field_validator("expires_at")
    @classmethod
    def validate_expires_at(cls, v: datetime) -> datetime:
        return ensure_utc(v)

    @field_validator("user_agent", mode="before")
    @classmethod
    def truncate_user_agent(cls, v: Optional[str]) -> Optional[str]:
        return _truncate_user_agent(v)


class RefreshTokenInDB(StrictBaseModel):
    """Full refresh token document stored in MongoDB (TTL indexed on expires_at)."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    user_id: PyObjectId
    token_hash: str = Field(..., min_length=64, max_length=128)
    family_id: str = Field(..., min_length=16, max_length=128)
    expires_at: datetime
    revoked_at: Optional[datetime] = Field(default=None)
    replaced_by: Optional[str] = Field(default=None, max_length=128)
    created_at: datetime = Field(default_factory=utc_now)
    user_agent: Optional[str] = Field(default=None, max_length=MAX_USER_AGENT_LENGTH)

    @field_validator("expires_at", "created_at")
    @classmethod
    def validate_utc(cls, v: datetime) -> datetime:
        return ensure_utc(v)

    @field_validator("revoked_at")
    @classmethod
    def validate_optional_utc(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(v) if v is not None else None

    @field_validator("user_agent", mode="before")
    @classmethod
    def truncate_user_agent(cls, v: Optional[str]) -> Optional[str]:
        return _truncate_user_agent(v)


class RefreshTokenPublicResponse(StrictBaseModel):
    """Session view — never exposes token_hash or replaced_by hash."""

    id: str = Field(..., min_length=24, max_length=24)
    user_id: str = Field(..., min_length=24, max_length=24)
    family_id: str = Field(..., min_length=16, max_length=128)
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    created_at: datetime
    user_agent: Optional[str] = None
