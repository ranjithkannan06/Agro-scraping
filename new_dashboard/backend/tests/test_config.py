"""Unit and subprocess tests for strict startup configuration & secrets validation."""
import base64
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config.settings import Settings

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_key(num_bytes: int = 32) -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(num_bytes)).decode("ascii")


def _valid_kwargs() -> dict:
    return {
        "APP_ENV": "test",
        "MONGODB_URI": "mongodb://127.0.0.1:27017",
        "DB_NAME": "harvesthub_dashboard_dev",
        "FIELD_ENCRYPTION_KEY": _make_key(32),
        "BLIND_INDEX_KEY": _make_key(32),
        "SUPER_ADMIN_EMAIL": "  Admin.User@Example.COM ",
    }


def test_valid_settings_loads_and_normalizes():
    cfg = Settings(_env_file=None, **_valid_kwargs())
    assert cfg.APP_ENV == "test"
    assert cfg.DB_NAME == "harvesthub_dashboard_dev"
    assert cfg.SUPER_ADMIN_EMAIL == "admin.user@example.com"
    assert len(cfg.field_encryption_key_bytes) == 32
    assert len(cfg.blind_index_key_bytes) == 32


@pytest.mark.parametrize(
    "missing_var",
    [
        "APP_ENV",
        "MONGODB_URI",
        "DB_NAME",
        "FIELD_ENCRYPTION_KEY",
        "BLIND_INDEX_KEY",
        "SUPER_ADMIN_EMAIL",
    ],
)
def test_missing_required_setting_fails(monkeypatch, missing_var):
    for var in (
        "APP_ENV",
        "MONGODB_URI",
        "DB_NAME",
        "FIELD_ENCRYPTION_KEY",
        "BLIND_INDEX_KEY",
        "SUPER_ADMIN_EMAIL",
    ):
        monkeypatch.delenv(var, raising=False)
    kwargs = _valid_kwargs()
    kwargs.pop(missing_var)
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None, **kwargs)
    assert missing_var in str(exc_info.value)


@pytest.mark.parametrize("bad_length", [0, 16, 24, 31, 33, 64])
def test_wrong_key_length_fails(bad_length):
    kwargs = _valid_kwargs()
    kwargs["FIELD_ENCRYPTION_KEY"] = _make_key(bad_length)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)

    kwargs2 = _valid_kwargs()
    kwargs2["BLIND_INDEX_KEY"] = _make_key(bad_length)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs2)


def test_invalid_base64_and_placeholder_keys_fail():
    for bad in ("not-valid-base64!!!", "REPLACE_WITH_BASE64_ENCODED_32_BYTE_KEY", "placeholder_key"):
        kwargs = _valid_kwargs()
        kwargs["FIELD_ENCRYPTION_KEY"] = bad
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **kwargs)


def test_identical_encryption_and_blind_index_keys_rejected():
    shared_key = _make_key(32)
    kwargs = _valid_kwargs()
    kwargs["FIELD_ENCRYPTION_KEY"] = shared_key
    kwargs["BLIND_INDEX_KEY"] = shared_key
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)


def test_secrets_redacted_in_repr():
    kwargs = _valid_kwargs()
    enc_raw = kwargs["FIELD_ENCRYPTION_KEY"]
    bidx_raw = kwargs["BLIND_INDEX_KEY"]
    cfg = Settings(_env_file=None, **kwargs)
    rendered = repr(cfg)
    assert enc_raw not in rendered
    assert bidx_raw not in rendered


def test_invalid_uri_db_name_and_email_fail():
    kwargs = _valid_kwargs()
    kwargs["MONGODB_URI"] = "http://localhost:27017"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)

    kwargs = _valid_kwargs()
    kwargs["DB_NAME"] = "invalid db name"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)

    kwargs = _valid_kwargs()
    kwargs["SUPER_ADMIN_EMAIL"] = "not-an-email"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)


def test_startup_fails_in_clean_subprocess_when_secret_missing():
    """Verify importing app.config.settings in a fresh process fails loudly if a required secret is absent."""
    minimal_env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "APP_ENV": "production",
        "MONGODB_URI": "mongodb://127.0.0.1:27017",
        "DB_NAME": "harvesthub_dashboard_dev",
        "SUPER_ADMIN_EMAIL": "admin@example.com",
        "BLIND_INDEX_KEY": _make_key(32),
        # FIELD_ENCRYPTION_KEY intentionally omitted
    }
    proc = subprocess.run(
        [sys.executable, "-c", "import app.config.settings"],
        cwd=str(BACKEND_ROOT),
        env=minimal_env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode != 0
    assert "FIELD_ENCRYPTION_KEY" in (proc.stderr + proc.stdout)
