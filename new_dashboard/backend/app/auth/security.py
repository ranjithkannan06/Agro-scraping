"""
Authentication & Token Security Core for HarvestHub New Dashboard.

Implements:
- Argon2id password hashing, verification, rehash checks, and constant-cost dummy verification
- Strict password policy (10..128 chars, common password blocklist, rejects email match)
- PyJWT HS256 access tokens with explicit algorithm pinning, required claims, and type=access
- Cryptographically random opaque refresh/verification/reset tokens stored as SHA-256 hashes only
- Keyed double-submit CSRF token generation & constant-time signature verification
"""
import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Tuple

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.low_level import Type
from jwt import InvalidTokenError

from app.config.settings import settings

_OBJECT_ID_HEX_RE = re.compile(r"^[0-9a-fA-F]{24}$")

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128
OPAQUE_TOKEN_BYTES = 32

_COMMON_PASSWORDS = frozenset({
    "1234567890",
    "12345678901",
    "123456789012",
    "0987654321",
    "password12",
    "password123",
    "password1234",
    "password@123",
    "passw0rd123",
    "qwerty1234",
    "qwerty12345",
    "qwertyuiop",
    "abcdefghij",
    "admin12345",
    "admin@1234",
    "administrator",
    "welcome123",
    "welcome1234",
    "letmein123",
    "iloveyou12",
    "changeme12",
    "changeme123",
    "harvesthub",
    "harvesthub1",
    "harvesthub12",
    "harvesthub123",
    "agriculture",
    "farmer1234",
    "test123456",
    "secret1234",
    "default123",
})

_ARGON2_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

# Generated once at module load so unknown-email login executes real Argon2id work
_DUMMY_PASSWORD_HASH: str = _ARGON2_HASHER.hash("Dummy!HarvestHub#TimingGuard_2026")


class PasswordPolicyError(ValueError):
    """Raised when a password violates strength or policy rules."""


class TokenValidationError(ValueError):
    """Raised when an access or CSRF token is invalid, expired, or forged."""


@dataclass(frozen=True)
class AccessTokenClaims:
    """Validated JWT access token payload."""

    sub: str
    ver: int
    jti: str
    iat: int
    exp: int
    fam: Optional[str] = None


def validate_password_policy(password: str, email: Optional[str] = None) -> str:
    """
    Validate password against Phase 2 policy:
    - string of 10 to 128 characters
    - not blank / whitespace-only or trivially repetitive
    - not in built-in common passwords list
    - not equal to the user's email (or local-part)
    """
    if not isinstance(password, str):
        raise PasswordPolicyError("Password must be a string.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"Password must not exceed {MAX_PASSWORD_LENGTH} characters.")
    if not password.strip():
        raise PasswordPolicyError("Password cannot be only whitespace.")
    if len(set(password)) < 3:
        raise PasswordPolicyError("Password is too repetitive.")

    lowered = password.strip().lower()
    if lowered in _COMMON_PASSWORDS:
        raise PasswordPolicyError("Password is too common; choose a stronger password.")

    if email is not None:
        normalized_email = email.strip().lower()
        if lowered == normalized_email:
            raise PasswordPolicyError("Password cannot be the same as your email address.")
        if "@" in normalized_email:
            local_part = normalized_email.split("@", 1)[0]
            if len(local_part) >= MIN_PASSWORD_LENGTH and lowered == local_part:
                raise PasswordPolicyError("Password cannot match your email username.")

    return password


def hash_password(password: str) -> str:
    """Hash a password using Argon2id."""
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string.")
    return _ARGON2_HASHER.hash(password)


def verify_password(plain_password: str, password_hash: Optional[str]) -> bool:
    """Verify a password against an Argon2id hash without raising on mismatch."""
    if not isinstance(plain_password, str) or not plain_password or not password_hash:
        return False
    try:
        return bool(_ARGON2_HASHER.verify(password_hash, plain_password))
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return True if an existing Argon2 hash parameters need upgrading."""
    if not isinstance(password_hash, str) or not password_hash:
        return True
    try:
        return bool(_ARGON2_HASHER.check_needs_rehash(password_hash))
    except InvalidHashError:
        return True


def run_dummy_password_verify(plain_password: str) -> None:
    """Execute a genuine Argon2id verify against the startup dummy hash to equalize timing."""
    verify_password(plain_password or "timing-guard", _DUMMY_PASSWORD_HASH)


def create_access_token(
    user_id: str,
    token_version: int,
    *,
    family_id: Optional[str] = None,
    expires_delta: Optional[timedelta] = None,
    extra_claims: Optional[Mapping[str, Any]] = None,
) -> str:
    """
    Create a signed HS256 JWT access token.
    Claims: sub, iat, exp, jti, type='access', ver (token_version), optional fam (family_id).
    """
    if not isinstance(user_id, str) or not _OBJECT_ID_HEX_RE.match(user_id):
        raise ValueError("user_id must be a valid ObjectId string.")
    if isinstance(token_version, bool) or not isinstance(token_version, int) or token_version < 0:
        raise ValueError("token_version must be a non-negative integer.")

    now = datetime.now(timezone.utc)
    delta = expires_delta if expires_delta is not None else timedelta(minutes=settings.ACCESS_TOKEN_MINUTES)
    exp = now + delta

    payload: dict[str, Any] = {
        "sub": user_id,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": uuid.uuid4().hex,
        "type": "access",
        "ver": token_version,
    }
    if family_id is not None:
        payload["fam"] = family_id
    if extra_claims:
        for k, v in extra_claims.items():
            if k in payload:
                raise ValueError(f"Cannot override reserved JWT claim '{k}'.")
            payload[k] = v

    return jwt.encode(
        payload,
        settings.jwt_secret_bytes,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> AccessTokenClaims:
    """
    Strictly decode and verify an access JWT:
    - Pins algorithm strictly to settings.JWT_ALGORITHM (HS256); rejects 'none' or algorithm swaps
    - Requires sub, iat, exp, jti, type, ver
    - Rejects expired tokens and any token where type != 'access'
    """
    if not isinstance(token, str) or not token.strip():
        raise TokenValidationError("Missing access token.")

    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise TokenValidationError("Malformed access token header.") from exc

    alg = header.get("alg")
    if alg != settings.JWT_ALGORITHM:
        raise TokenValidationError("Invalid access token algorithm.")

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_bytes,
            algorithms=[settings.JWT_ALGORITHM],
            options={
                "require": ["sub", "iat", "exp", "jti", "type", "ver"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
            },
        )
    except InvalidTokenError as exc:
        raise TokenValidationError("Invalid or expired access token.") from exc

    if payload.get("type") != "access":
        raise TokenValidationError("Invalid token type.")

    sub = payload.get("sub")
    if not isinstance(sub, str) or not _OBJECT_ID_HEX_RE.match(sub):
        raise TokenValidationError("Invalid token subject.")

    ver = payload.get("ver")
    if isinstance(ver, bool) or not isinstance(ver, int) or ver < 0:
        raise TokenValidationError("Invalid token version.")

    jti = payload.get("jti")
    if not isinstance(jti, str) or not jti:
        raise TokenValidationError("Invalid token jti.")

    fam = payload.get("fam")
    if fam is not None and not isinstance(fam, str):
        raise TokenValidationError("Invalid token family.")

    return AccessTokenClaims(
        sub=sub,
        ver=ver,
        jti=jti,
        iat=int(payload["iat"]),
        exp=int(payload["exp"]),
        fam=fam,
    )


def hash_opaque_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest of an opaque token for safe DB storage."""
    if not isinstance(raw_token, str) or not raw_token:
        raise ValueError("Token must be a non-empty string.")
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_opaque_token(num_bytes: int = OPAQUE_TOKEN_BYTES) -> Tuple[str, str]:
    """Generate a high-entropy URL-safe token (>= 32 bytes) and its SHA-256 hex digest."""
    if num_bytes < OPAQUE_TOKEN_BYTES:
        raise ValueError(f"Opaque token entropy must be at least {OPAQUE_TOKEN_BYTES} bytes.")
    raw = secrets.token_urlsafe(num_bytes)
    return raw, hash_opaque_token(raw)


def generate_family_id() -> str:
    """Generate a unique refresh token family identifier."""
    return secrets.token_urlsafe(24)


def create_csrf_token() -> str:
    """Create a CSRF_SECRET-authenticated double-submit token ('<nonce>.<sig>')."""
    nonce = secrets.token_urlsafe(24)
    sig = hmac.new(
        settings.csrf_secret_bytes,
        nonce.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{nonce}.{sig}"


def verify_csrf_token(cookie_token: Optional[str], header_token: Optional[str]) -> bool:
    """Verify double-submit CSRF cookie and header tokens using constant-time comparison."""
    if not cookie_token or not header_token:
        return False
    if not hmac.compare_digest(cookie_token, header_token):
        return False
    if "." not in cookie_token:
        return False
    nonce, provided_sig = cookie_token.split(".", 1)
    if not nonce or not provided_sig:
        return False
    expected_sig = hmac.new(
        settings.csrf_secret_bytes,
        nonce.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(provided_sig, expected_sig)
