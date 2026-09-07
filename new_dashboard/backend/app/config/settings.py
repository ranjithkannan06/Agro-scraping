"""
Application Configuration Settings.
Loads strongly-typed settings from environment variables with safe defaults.
"""
from typing import List
from pydantic import Field, AliasChoices
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration."""

    APP_NAME: str = "HarvestHub New Dashboard API"
    APP_VERSION: str = "0.2.0"
    APP_ENV: str = "development"
    DEBUG: bool = True

    # Server settings (Isolated port 8001)
    HOST: str = "127.0.0.1"
    PORT: int = 8001

    # CORS settings
    ALLOWED_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # Database Settings (STRICTLY ISOLATED FROM PRODUCTION)
    MONGODB_URI: str = "mongodb://127.0.0.1:27017"
    MONGODB_DATABASE: str = Field(
        default="harvesthub_dashboard_dev",
        validation_alias=AliasChoices("MONGODB_DATABASE", "MONGODB_DB_NAME"),
    )
    MONGODB_MIN_POOL_SIZE: int = 5
    MONGODB_MAX_POOL_SIZE: int = 50
    MONGODB_TIMEOUT_MS: int = 3000

    @property
    def MONGODB_DB_NAME(self) -> str:
        """Alias for backward compatibility."""
        return self.MONGODB_DATABASE

    # Future Redis Settings (isolated placeholder)
    REDIS_URL: str = "redis://127.0.0.1:6379/0"
    SESSION_SECRET: str = "insecure_dev_session_secret_for_foundation_only"

    # Future Firebase Settings (isolated placeholders)
    FIREBASE_PROJECT_ID: str = ""
    FIREBASE_CLIENT_EMAIL: str = ""
    FIREBASE_PRIVATE_KEY: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )


settings = Settings()
