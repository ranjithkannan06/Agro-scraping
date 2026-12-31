"""
Application Configuration Settings for HarvestHub New Dashboard.

Security contract:
- Required secrets and environment settings have NO default or fallback values.
- Startup fails immediately with a clear error if any required value is missing,
  invalid, a placeholder, or decodes to fewer than the required bytes.
- Sensitive keys are stored as SecretStr so they are redacted in repr/str/logs.
"""
import base64
import binascii
import re
from functools import lru_cache
from typing import List, Literal, Optional

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EMAIL_PATTERN = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")
REQUIRED_KEY_BYTES = 32
_PLACEHOLDER_MARKERS = ("replace_with", "placeholder", "change_me", "your_key_here", "example")
_BASE64_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9+/_-]+={0,2}$")


def _reject_empty_or_placeholder(raw_value: str, field_name: str) -> str:
    cleaned = raw_value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    lowered = cleaned.lower()
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        raise ValueError(
            f"{field_name} still contains a placeholder value. Generate a high-entropy secret."
        )
    return cleaned


def _decode_strict_32_byte_key(raw_value: str, field_name: str) -> bytes:
    """Decode a base64 (standard or URL-safe) string and require exactly 32 raw bytes."""
    cleaned = _reject_empty_or_placeholder(raw_value, field_name)
    normalized = cleaned.replace("-", "+").replace("_", "/")
    if len(normalized) % 4 == 1:
        raise ValueError(f"{field_name} must be a valid base64-encoded 32-byte key.")
    padded = normalized + ("=" * ((4 - len(normalized) % 4) % 4))
    try:
        decoded = base64.b64decode(padded.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a valid base64-encoded 32-byte key.") from exc

    if len(decoded) != REQUIRED_KEY_BYTES:
        raise ValueError(
            f"{field_name} must decode to exactly {REQUIRED_KEY_BYTES} bytes, got {len(decoded)}."
        )
    return decoded


def _validate_min_secret_bytes(raw_value: str, field_name: str, min_bytes: int = 32) -> bytes:
    """
    Validate a secret string (JWT_SECRET / CSRF_SECRET) has at least `min_bytes` of entropy.
    If base64/urlsafe-base64 formatted, verify the decoded byte length >= min_bytes so
    short keys cannot masquerade as 32-char strings. Rejects low-diversity values.
    """
    cleaned = _reject_empty_or_placeholder(raw_value, field_name)
    if _BASE64_TOKEN_PATTERN.match(cleaned) and len(cleaned) % 4 != 1:
        normalized = cleaned.replace("-", "+").replace("_", "/")
        padded = normalized + ("=" * ((4 - len(normalized) % 4) % 4))
        try:
            raw_bytes = base64.b64decode(padded.encode("ascii"), validate=True)
        except (binascii.Error, UnicodeEncodeError, ValueError):
            raw_bytes = cleaned.encode("utf-8")
    else:
        raw_bytes = cleaned.encode("utf-8")

    if len(raw_bytes) < min_bytes:
        raise ValueError(
            f"{field_name} must be at least {min_bytes} bytes, got {len(raw_bytes)}."
        )
    if len(set(raw_bytes)) < 8:
        raise ValueError(f"{field_name} has insufficient character/byte diversity.")
    return raw_bytes


class Settings(BaseSettings):
    """Centralized, strictly validated application settings."""

    APP_NAME: str = "HarvestHub New Dashboard API"
    APP_VERSION: str = "0.4.0"
    APP_ENV: Literal["development", "staging", "production", "test"]
    DEBUG: bool = False

    # Server settings (isolated port 8001)
    HOST: str = "127.0.0.1"
    PORT: int = Field(default=8001, ge=1, le=65535)

    # CORS & frontend settings
    ALLOWED_ORIGINS: List[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )
    FRONTEND_URL: str = "http://localhost:5173"

    # Database settings (REQUIRED — no defaults/fallbacks)
    MONGODB_URI: str
    DB_NAME: str
    MONGODB_MIN_POOL_SIZE: int = Field(default=5, ge=0, le=500)
    MONGODB_MAX_POOL_SIZE: int = Field(default=50, ge=1, le=1000)
    MONGODB_TIMEOUT_MS: int = Field(default=3000, ge=100, le=60000)

    # Secrets & crypto keys (REQUIRED — no defaults/fallbacks)
    FIELD_ENCRYPTION_KEY: SecretStr
    BLIND_INDEX_KEY: SecretStr
    SUPER_ADMIN_EMAIL: str
    JWT_SECRET: SecretStr
    CSRF_SECRET: SecretStr

    # JWT & session settings
    JWT_ALGORITHM: Literal["HS256"] = "HS256"
    ACCESS_TOKEN_MINUTES: int = Field(default=15, ge=1, le=1440)
    REFRESH_TOKEN_DAYS: int = Field(default=7, ge=1, le=90)

    # Cookie settings
    COOKIE_SECURE: bool = True
    COOKIE_DOMAIN: Optional[str] = None

    # Email delivery settings
    EMAIL_BACKEND: Literal["console", "smtp"] = "console"
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[SecretStr] = None
    SMTP_FROM_EMAIL: Optional[str] = None
    SMTP_USE_TLS: bool = True

    # Phases 3 & 4 Domain & Compliance Settings (non-secret defaults)
    CURRENT_CONSENT_VERSION: str = Field(default="1.0", min_length=1, max_length=32)
    REVEAL_PHONE_DAILY_LIMIT: int = Field(default=20, ge=1, le=1000)
    DELETION_GRACE_DAYS: int = Field(default=30, ge=1, le=365)
    MARKET_API_URL: str = "http://127.0.0.1:8000/api"
    PRICE_LOOKBACK_DAYS: int = Field(default=14, ge=1, le=365)

    @field_validator("MONGODB_URI")
    @classmethod
    def validate_mongodb_uri(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned or not cleaned.startswith(("mongodb://", "mongodb+srv://")):
            raise ValueError("MONGODB_URI must start with 'mongodb://' or 'mongodb+srv://'.")
        return cleaned

    @field_validator("DB_NAME")
    @classmethod
    def validate_db_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned or any(ch.isspace() for ch in cleaned):
            raise ValueError("DB_NAME must be a non-empty database name with no whitespace.")
        if any(ch in cleaned for ch in '/\\."$*<>:|?'):
            raise ValueError("DB_NAME contains characters forbidden by MongoDB.")
        return cleaned

    @field_validator("FRONTEND_URL")
    @classmethod
    def validate_frontend_url(cls, v: str) -> str:
        cleaned = v.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("FRONTEND_URL must start with 'http://' or 'https://'.")
        return cleaned

    @field_validator("COOKIE_DOMAIN", "SMTP_HOST", "SMTP_USERNAME", mode="before")
    @classmethod
    def empty_str_to_none(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, str):
            stripped = v.strip()
            return stripped if stripped else None
        return v

    @field_validator("SMTP_FROM_EMAIL", mode="before")
    @classmethod
    def validate_smtp_from_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, str):
            cleaned = v.strip().lower()
            if not cleaned:
                return None
            if len(cleaned) > 254 or not EMAIL_PATTERN.match(cleaned):
                raise ValueError("SMTP_FROM_EMAIL must be a valid email address.")
            return cleaned
        raise ValueError("SMTP_FROM_EMAIL must be a string.")

    @field_validator("FIELD_ENCRYPTION_KEY")
    @classmethod
    def validate_field_encryption_key(cls, v: SecretStr) -> SecretStr:
        _decode_strict_32_byte_key(v.get_secret_value(), "FIELD_ENCRYPTION_KEY")
        return v

    @field_validator("BLIND_INDEX_KEY")
    @classmethod
    def validate_blind_index_key(cls, v: SecretStr) -> SecretStr:
        _decode_strict_32_byte_key(v.get_secret_value(), "BLIND_INDEX_KEY")
        return v

    @field_validator("JWT_SECRET")
    @classmethod
    def validate_jwt_secret(cls, v: SecretStr) -> SecretStr:
        _validate_min_secret_bytes(v.get_secret_value(), "JWT_SECRET", min_bytes=32)
        return v

    @field_validator("CSRF_SECRET")
    @classmethod
    def validate_csrf_secret(cls, v: SecretStr) -> SecretStr:
        _validate_min_secret_bytes(v.get_secret_value(), "CSRF_SECRET", min_bytes=32)
        return v

    @field_validator("SUPER_ADMIN_EMAIL")
    @classmethod
    def validate_super_admin_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not cleaned or len(cleaned) > 254 or not EMAIL_PATTERN.match(cleaned):
            raise ValueError("SUPER_ADMIN_EMAIL must be a valid email address.")
        return cleaned

    @model_validator(mode="after")
    def validate_cross_field_constraints(self) -> "Settings":
        secrets_map = {
            "FIELD_ENCRYPTION_KEY": self.field_encryption_key_bytes,
            "BLIND_INDEX_KEY": self.blind_index_key_bytes,
            "JWT_SECRET": self.jwt_secret_bytes,
            "CSRF_SECRET": self.csrf_secret_bytes,
        }
        seen: dict[bytes, str] = {}
        for name, raw in secrets_map.items():
            if raw in seen:
                raise ValueError(f"{name} and {seen[raw]} must be distinct keys.")
            seen[raw] = name

        if self.MONGODB_MIN_POOL_SIZE > self.MONGODB_MAX_POOL_SIZE:
            raise ValueError("MONGODB_MIN_POOL_SIZE cannot exceed MONGODB_MAX_POOL_SIZE.")

        if self.APP_ENV == "production" and not self.COOKIE_SECURE:
            raise ValueError("COOKIE_SECURE must be True when APP_ENV is 'production'.")

        if self.EMAIL_BACKEND == "smtp":
            missing = []
            if not self.SMTP_HOST:
                missing.append("SMTP_HOST")
            if not self.SMTP_USERNAME:
                missing.append("SMTP_USERNAME")
            if not self.SMTP_PASSWORD or not self.SMTP_PASSWORD.get_secret_value().strip():
                missing.append("SMTP_PASSWORD")
            if not self.SMTP_FROM_EMAIL:
                missing.append("SMTP_FROM_EMAIL")
            if missing:
                raise ValueError(
                    f"SMTP email backend requires: {', '.join(missing)}."
                )
        return self

    @property
    def field_encryption_key_bytes(self) -> bytes:
        """Return decoded 32-byte AES-256-GCM key."""
        return _decode_strict_32_byte_key(
            self.FIELD_ENCRYPTION_KEY.get_secret_value(),
            "FIELD_ENCRYPTION_KEY",
        )

    @property
    def blind_index_key_bytes(self) -> bytes:
        """Return decoded 32-byte HMAC-SHA256 key."""
        return _decode_strict_32_byte_key(
            self.BLIND_INDEX_KEY.get_secret_value(),
            "BLIND_INDEX_KEY",
        )

    @property
    def jwt_secret_bytes(self) -> bytes:
        """Return validated JWT signing secret bytes (>= 32 bytes)."""
        return _validate_min_secret_bytes(
            self.JWT_SECRET.get_secret_value(),
            "JWT_SECRET",
            min_bytes=32,
        )

    @property
    def csrf_secret_bytes(self) -> bytes:
        """Return validated CSRF HMAC secret bytes (>= 32 bytes)."""
        return _validate_min_secret_bytes(
            self.CSRF_SECRET.get_secret_value(),
            "CSRF_SECRET",
            min_bytes=32,
        )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance, failing fast if required env vars are invalid."""
    return Settings()


settings = get_settings()
