"""
Application Configuration Settings for HarvestHub New Dashboard.

Security contract:
- Required secrets and environment settings have NO default or fallback values.
- Startup fails immediately with a clear error if any required value is missing,
  invalid, a placeholder, or decodes to the wrong byte length.
- Sensitive keys are stored as SecretStr so they are redacted in repr/str/logs.
"""
import base64
import binascii
import re
from functools import lru_cache
from typing import List, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EMAIL_PATTERN = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")
REQUIRED_KEY_BYTES = 32
_PLACEHOLDER_MARKERS = ("replace_with", "placeholder", "change_me", "your_key_here", "example")


def _decode_strict_32_byte_key(raw_value: str, field_name: str) -> bytes:
    """Decode a base64 (standard or URL-safe) string and require exactly 32 raw bytes."""
    cleaned = raw_value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    lowered = cleaned.lower()
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        raise ValueError(
            f"{field_name} still contains a placeholder value. Generate a 32-byte random key."
        )
    # Reject invalid base64 characters / padding before decoding (supports standard and URL-safe base64)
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


class Settings(BaseSettings):
    """Centralized, strictly validated application settings."""

    APP_NAME: str = "HarvestHub New Dashboard API"
    APP_VERSION: str = "0.3.0"
    APP_ENV: Literal["development", "staging", "production", "test"]
    DEBUG: bool = False

    # Server settings (isolated port 8001)
    HOST: str = "127.0.0.1"
    PORT: int = Field(default=8001, ge=1, le=65535)

    # CORS settings
    ALLOWED_ORIGINS: List[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )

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

    @field_validator("SUPER_ADMIN_EMAIL")
    @classmethod
    def validate_super_admin_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not cleaned or len(cleaned) > 254 or not EMAIL_PATTERN.match(cleaned):
            raise ValueError("SUPER_ADMIN_EMAIL must be a valid email address.")
        return cleaned

    @model_validator(mode="after")
    def validate_distinct_keys_and_pool(self) -> "Settings":
        if self.field_encryption_key_bytes == self.blind_index_key_bytes:
            raise ValueError("FIELD_ENCRYPTION_KEY and BLIND_INDEX_KEY must be distinct keys.")
        if self.MONGODB_MIN_POOL_SIZE > self.MONGODB_MAX_POOL_SIZE:
            raise ValueError("MONGODB_MIN_POOL_SIZE cannot exceed MONGODB_MAX_POOL_SIZE.")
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
