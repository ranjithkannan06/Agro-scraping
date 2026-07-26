import os
from pydantic_settings import BaseSettings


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

    class Config:
        env_file = ".env"
        extra = "ignore"

    @property
    def effective_mongodb_url(self) -> str:
        """
        Resolve the correct MongoDB host for the current environment.

        When running outside Docker (no /.dockerenv) the Docker Compose service
        hostname 'mongodb' is unreachable; rewrite it to 127.0.0.1 automatically.
        """
        raw = self.MONGODB_URL
        if not os.path.exists("/.dockerenv") and "mongodb://mongodb:" in raw:
            return raw.replace("mongodb://mongodb:", "mongodb://127.0.0.1:")
        return raw


settings = Settings()
