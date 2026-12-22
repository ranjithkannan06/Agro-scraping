"""
Profile Data Model and Strict Pydantic v2 Schemas (collection: profiles, replacing farmers).

Security guarantees:
- phone is NEVER stored in plaintext; ProfileInDB stores only phone_enc and phone_bidx.
- Minimal profile created at signup stores consent + full_name with optional phone/district.
- ProfileCreate / ProfileUpdate forbid extra fields (including owner_id injection).
- Public and Private response models NEVER expose phone_enc or phone_bidx.
- Explicit projections govern every MongoDB query.
"""
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import Field, field_validator

from app.core.crypto import CryptoError, normalize_phone
from app.schemas.common import (
    ExactDecimal,
    PyObjectId,
    StrictBaseModel,
    StrictTimestampedModel,
    ensure_utc,
    utc_now,
)

MAX_LAND_ACRES = Decimal("100000")


class PreferredLanguage(str, Enum):
    """Supported user interface languages."""
    EN = "en"
    TA = "ta"


# Explicit MongoDB field projections
PROFILE_DB_READ_PROJECTION = {
    "_id": 1,
    "owner_id": 1,
    "full_name": 1,
    "phone_enc": 1,
    "village": 1,
    "district": 1,
    "state": 1,
    "land_acres": 1,
    "preferred_language": 1,
    "consent_accepted": 1,
    "consent_version": 1,
    "consent_at": 1,
    "created_at": 1,
    "updated_at": 1,
}

PROFILE_PUBLIC_PROJECTION = {
    "_id": 1,
    "owner_id": 1,
    "full_name": 1,
    "village": 1,
    "district": 1,
    "state": 1,
    "land_acres": 1,
    "preferred_language": 1,
    "created_at": 1,
}

PROFILE_MASKED_PROJECTION = {
    "_id": 1,
    "owner_id": 1,
    "phone_enc": 1,
}

PROFILE_NAME_PROJECTION = {
    "_id": 1,
    "owner_id": 1,
    "full_name": 1,
}


def _validate_plaintext_phone(value: str) -> str:
    try:
        return normalize_phone(value)
    except CryptoError as exc:
        raise ValueError(str(exc)) from exc


class MinimalProfileCreate(StrictBaseModel):
    """Minimal consent-backed profile created automatically during customer signup."""

    full_name: str = Field(..., min_length=2, max_length=100)
    consent_accepted: bool = Field(default=True)
    consent_version: str = Field(..., min_length=1, max_length=32)
    consent_at: datetime = Field(default_factory=utc_now)
    preferred_language: PreferredLanguage = Field(default=PreferredLanguage.EN)

    @field_validator("consent_accepted")
    @classmethod
    def require_consent(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("consent_accepted must be True.")
        return v

    @field_validator("consent_at")
    @classmethod
    def validate_consent_at(cls, v: datetime) -> datetime:
        return ensure_utc(v)


class ProfileCreate(StrictBaseModel):
    """Customer profile creation payload. owner_id is intentionally absent and forbidden."""

    full_name: str = Field(..., min_length=2, max_length=100)
    phone: str = Field(..., min_length=10, max_length=22)
    village: Optional[str] = Field(default=None, min_length=1, max_length=100)
    district: str = Field(..., min_length=2, max_length=100)
    state: str = Field(default="Tamil Nadu", min_length=2, max_length=100)
    land_acres: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"), le=MAX_LAND_ACRES)
    preferred_language: PreferredLanguage = Field(default=PreferredLanguage.EN)
    consent_version: str = Field(..., min_length=1, max_length=32)
    consent_at: datetime = Field(default_factory=utc_now)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        return _validate_plaintext_phone(v)

    @field_validator("consent_at")
    @classmethod
    def validate_consent_at(cls, v: datetime) -> datetime:
        return ensure_utc(v)


class ProfileUpdate(StrictBaseModel):
    """Customer profile partial update payload. owner_id is intentionally absent and forbidden."""

    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    phone: Optional[str] = Field(default=None, min_length=10, max_length=22)
    village: Optional[str] = Field(default=None, min_length=1, max_length=100)
    district: Optional[str] = Field(default=None, min_length=2, max_length=100)
    state: Optional[str] = Field(default=None, min_length=2, max_length=100)
    land_acres: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"), le=MAX_LAND_ACRES)
    preferred_language: Optional[PreferredLanguage] = None
    consent_version: Optional[str] = Field(default=None, min_length=1, max_length=32)
    consent_at: Optional[datetime] = None

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        return _validate_plaintext_phone(v) if v is not None else None

    @field_validator("consent_at")
    @classmethod
    def validate_consent_at(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(v) if v is not None else None


class ProfileInDB(StrictTimestampedModel):
    """MongoDB document representation — phone stored encrypted with HMAC blind index only."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    owner_id: PyObjectId
    full_name: str = Field(..., min_length=2, max_length=100)
    phone_enc: Optional[str] = Field(default=None, min_length=4, max_length=512, pattern=r"^v[1-9][0-9]*:.+$")
    phone_bidx: Optional[str] = Field(default=None, min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    village: Optional[str] = Field(default=None, min_length=1, max_length=100)
    district: Optional[str] = Field(default=None, min_length=2, max_length=100)
    state: str = Field(default="Tamil Nadu", min_length=2, max_length=100)
    land_acres: Optional[ExactDecimal] = Field(default=None, gt=Decimal("0"), le=MAX_LAND_ACRES)
    preferred_language: PreferredLanguage = Field(default=PreferredLanguage.EN)
    consent_accepted: bool = Field(default=True)
    consent_version: str = Field(..., min_length=1, max_length=32)
    consent_at: datetime = Field(default_factory=utc_now)
    deleted_at: Optional[datetime] = Field(default=None)

    @field_validator("consent_at")
    @classmethod
    def validate_consent_at(cls, v: datetime) -> datetime:
        return ensure_utc(v)

    @field_validator("deleted_at")
    @classmethod
    def validate_deleted_at(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(v) if v is not None else None


class ProfilePublicResponse(StrictBaseModel):
    """Public profile view — never includes phone, phone_enc, phone_bidx, or consent internals."""

    id: str = Field(..., min_length=24, max_length=24)
    owner_id: str = Field(..., min_length=24, max_length=24)
    full_name: str
    phone_masked: Optional[str] = Field(default=None, max_length=20)
    village: Optional[str] = None
    district: Optional[str] = None
    state: str
    land_acres: Optional[ExactDecimal] = None
    preferred_language: PreferredLanguage
    created_at: datetime


class ProfilePrivateResponse(StrictBaseModel):
    """Owner's own decrypted profile view — never includes phone_enc or phone_bidx."""

    id: str = Field(..., min_length=24, max_length=24)
    owner_id: str = Field(..., min_length=24, max_length=24)
    full_name: str
    phone: Optional[str] = None
    phone_masked: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    state: str
    land_acres: Optional[ExactDecimal] = None
    preferred_language: PreferredLanguage
    consent_accepted: bool = True
    consent_version: str
    consent_at: datetime
    created_at: datetime
    updated_at: datetime
