"""
Pytest bootstrap configuration.

Sets ephemeral, runtime-generated test environment variables BEFORE importing app.*
so tests never rely on hardcoded secrets or a committed .env file.
Missing-secret startup failure is tested separately in clean subprocesses and with _env_file=None.
"""
import base64
import os
import secrets


def _ephemeral_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "harvesthub_dashboard_dev")
os.environ.setdefault("SUPER_ADMIN_EMAIL", "superadmin.test@example.com")
os.environ.setdefault("FIELD_ENCRYPTION_KEY", _ephemeral_key())
os.environ.setdefault("BLIND_INDEX_KEY", _ephemeral_key())
os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(32))
os.environ.setdefault("CSRF_SECRET", secrets.token_urlsafe(32))
os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("EMAIL_BACKEND", "console")
