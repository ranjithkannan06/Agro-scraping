from pathlib import Path
import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
if os.getenv("HARVEST_COPY_ONLY") == "1":
    ENV_FILE = None
else:
    load_dotenv(ENV_FILE, override=False)


class Settings(BaseSettings):
    MONGODB_URL: str = "mongodb://localhost:27017"
    DATABASE_NAME: str = "harvesthub"

    # JWT fields are kept for future authentication implementation.
    # They are not currently enforced by any middleware.
    JWT_SECRET: str = "CHANGE_ME"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 hours

    # Internal service auth token (verified on /api/internal/* endpoints)
    INTERNAL_API_SECRET: str = ""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    @property
    def effective_mongodb_url(self) -> str:
        """
        Resolve the correct MongoDB host for the current environment.

        When running inside Docker (/.dockerenv exists) and MONGODB_URL points to localhost,
        rewrite to container service name 'mongodb'.
        When running outside Docker, rewrite 'mongodb' hostname to 127.0.0.1 automatically.
        """
        raw = self.MONGODB_URL
        if os.path.exists("/.dockerenv") and "mongodb://localhost" in raw:
            return raw.replace("mongodb://localhost", "mongodb://mongodb")
        if os.path.exists("/.dockerenv") and "mongodb://127.0.0.1" in raw:
            return raw.replace("mongodb://127.0.0.1", "mongodb://mongodb")
        if not os.path.exists("/.dockerenv") and "mongodb://mongodb:" in raw:
            return raw.replace("mongodb://mongodb:", "mongodb://127.0.0.1:")
        return raw



settings = Settings()
