"""
Strict Request and Response Schemas for Auth and Admin Endpoints (Phase 2).
All request models forbid extra fields (rejecting role/owner_id mass-assignment).
"""
from typing import Any, Optional

from pydantic import Field, field_validator

from app.schemas.common import StrictBaseModel, normalize_email
from app.schemas.user import UserRole


class SignupRequest(StrictBaseModel):
    """Public signup payload. Always creates role=customer; any role field is ignored."""

    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=100)
    consent_accepted: bool = Field(...)
    consent_version: str = Field(..., min_length=1, max_length=32)
    role: Optional[Any] = Field(default=None, exclude=True)

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return normalize_email(v)

    @field_validator("consent_accepted")
    @classmethod
    def require_consent(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("Consent must be accepted to create an account.")
        return v


class VerifyEmailRequest(StrictBaseModel):
    token: str = Field(..., min_length=16, max_length=512)


class LoginRequest(StrictBaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return normalize_email(v)


class RefreshRequest(StrictBaseModel):
    refresh_token: Optional[str] = Field(default=None, min_length=16, max_length=512)


class LogoutRequest(StrictBaseModel):
    refresh_token: Optional[str] = Field(default=None, min_length=16, max_length=512)


class ForgotPasswordRequest(StrictBaseModel):
    email: str = Field(..., min_length=5, max_length=254)

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return normalize_email(v)


class ResetPasswordRequest(StrictBaseModel):
    token: str = Field(..., min_length=16, max_length=512)
    new_password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordRequest(StrictBaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=1, max_length=128)


class AdminInviteRequest(StrictBaseModel):
    email: str = Field(..., min_length=5, max_length=254)

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return normalize_email(v)


class AuthMessageResponse(StrictBaseModel):
    message: str


class AuthMeResponse(StrictBaseModel):
    """Safe authenticated user view — never includes password_hash or token_version."""

    id: str = Field(..., min_length=24, max_length=24)
    email: str = Field(..., min_length=5, max_length=254)
    role: UserRole
    name: Optional[str] = Field(default=None, max_length=100)


class TokenBundleResponse(StrictBaseModel):
    """Token payload returned for mobile clients (X-Client: mobile)."""

    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int
    user: AuthMeResponse


class AdminActionResponse(StrictBaseModel):
    message: str
    user_id: str = Field(..., min_length=24, max_length=24)
    role: UserRole
    status: str
