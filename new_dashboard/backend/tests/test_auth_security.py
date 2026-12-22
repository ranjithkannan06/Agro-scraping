"""Unit tests for Argon2id password hashing, password policy, PyJWT access tokens, and opaque/CSRF tokens."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from bson import ObjectId

from app.auth.security import (
    PasswordPolicyError,
    TokenValidationError,
    create_access_token,
    create_csrf_token,
    decode_access_token,
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    needs_rehash,
    run_dummy_password_verify,
    validate_password_policy,
    verify_csrf_token,
    verify_password,
)
from app.config.settings import settings


def test_argon2id_hash_verify_and_needs_rehash():
    pw = "StrongFarm!Harvest2026"
    hashed = hash_password(pw)
    assert hashed.startswith("$argon2id$")
    assert pw not in hashed
    assert verify_password(pw, hashed) is True
    assert verify_password("WrongPassword!2026", hashed) is False
    assert verify_password(pw, None) is False
    assert verify_password(pw, "malformed-hash") is False
    assert needs_rehash(hashed) is False
    assert needs_rehash("$argon2id$v=19$m=1024,t=1,p=1$c2FsdHNhbHRzYWx0$aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa") is True

    # Dummy verify executes cleanly without raising
    run_dummy_password_verify("any-attempted-password")


def test_password_policy_enforcement():
    assert validate_password_policy("FreshHarvest!2026", "farmer@example.com") == "FreshHarvest!2026"

    # Too short / too long / blank / repetitive
    for bad in ("Short1!", "x" * 129, "          ", "aaaaaaaaaa"):
        with pytest.raises(PasswordPolicyError):
            validate_password_policy(bad, "farmer@example.com")

    # Common passwords rejected (case-insensitive)
    for common in ("password123", "PASSWORD1234", "1234567890", "HarvestHub123", "qwerty1234"):
        with pytest.raises(PasswordPolicyError):
            validate_password_policy(common, "farmer@example.com")

    # Password matching email or long local-part rejected
    with pytest.raises(PasswordPolicyError):
        validate_password_policy("Farmer@Example.Com", "farmer@example.com")
    with pytest.raises(PasswordPolicyError):
        validate_password_policy("rameshkumar123", "RameshKumar123@example.com")


def test_access_token_round_trip_and_required_claims():
    uid = str(ObjectId())
    token = create_access_token(uid, token_version=3, family_id="fam_1234567890123456")
    claims = decode_access_token(token)
    assert claims.sub == uid
    assert claims.ver == 3
    assert claims.fam == "fam_1234567890123456"
    assert claims.jti
    assert claims.exp > claims.iat


def test_expired_access_token_rejected():
    uid = str(ObjectId())
    expired = create_access_token(uid, token_version=0, expires_delta=timedelta(seconds=-5))
    with pytest.raises(TokenValidationError):
        decode_access_token(expired)


def test_alg_none_and_algorithm_swap_and_tampering_rejected():
    uid = str(ObjectId())
    now = datetime.now(timezone.utc)
    payload = {
        "sub": uid,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
        "jti": "testjti123",
        "type": "access",
        "ver": 0,
    }

    # alg=none unsigned token
    none_token = jwt.encode(payload, None, algorithm="none")
    with pytest.raises(TokenValidationError):
        decode_access_token(none_token)

    # Different HMAC algorithm (HS512)
    hs512_token = jwt.encode(payload, settings.jwt_secret_bytes, algorithm="HS512")
    with pytest.raises(TokenValidationError):
        decode_access_token(hs512_token)

    # Tampered payload / signature
    valid = create_access_token(uid, token_version=0)
    parts = valid.split(".")
    tampered = f"{parts[0]}.{parts[1][:-2]}aa.{parts[2]}"
    with pytest.raises(TokenValidationError):
        decode_access_token(tampered)

    # Wrong token type (e.g. refresh)
    bad_type = jwt.encode({**payload, "type": "refresh"}, settings.jwt_secret_bytes, algorithm="HS256")
    with pytest.raises(TokenValidationError):
        decode_access_token(bad_type)

    # Wrong signing secret
    wrong_secret = jwt.encode(payload, b"wrong-secret-" * 4, algorithm="HS256")
    with pytest.raises(TokenValidationError):
        decode_access_token(wrong_secret)

    # Missing exp
    no_exp = jwt.encode({k: v for k, v in payload.items() if k != "exp"}, settings.jwt_secret_bytes, algorithm="HS256")
    with pytest.raises(TokenValidationError):
        decode_access_token(no_exp)


def test_refresh_and_csrf_tokens():
    raw, token_hash = generate_opaque_token(32)
    assert len(raw) >= 43
    assert len(token_hash) == 64
    assert raw != token_hash
    assert hash_opaque_token(raw) == token_hash

    csrf = create_csrf_token()
    assert verify_csrf_token(csrf, csrf) is True
    assert verify_csrf_token(csrf, csrf + "x") is False
    assert verify_csrf_token(None, csrf) is False
    assert verify_csrf_token("forged.token", "forged.token") is False
