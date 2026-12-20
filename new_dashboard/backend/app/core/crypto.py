"""
Field-level encryption (AES-256-GCM) and HMAC-SHA256 blind indexing.

Ciphertext format:
    "<version>:<urlsafe_b64(nonce_12_bytes || ciphertext || gcm_tag_16_bytes)>"
Example:
    "v1:..."

Security guarantees:
- Random 96-bit nonce generated per encryption (same plaintext -> different ciphertext).
- Authenticated encryption (AES-256-GCM) rejects tampered ciphertext, nonce, tag, or AAD.
- Version prefix enables seamless future key rotation via key rings.
- Blind index uses HMAC-SHA256 with a separate 32-byte key over normalized input.
- Plaintext values, ciphertexts, and key material are NEVER logged or included in errors.
"""
import base64
import binascii
import hashlib
import hmac
import os
import re
from typing import Mapping, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ACTIVE_KEY_VERSION = "v1"
KEY_BYTE_LENGTH = 32
NONCE_BYTE_LENGTH = 12
_VERSION_PATTERN = re.compile(r"^v[1-9][0-9]*$")
_PHONE_STRIP_PATTERN = re.compile(r"[\s\-\(\)\.]+")
_PHONE_CANONICAL_PATTERN = re.compile(r"^[0-9]{10,15}$")


class CryptoError(ValueError):
    """Raised on encryption, decryption, key, or normalization failure without leaking secrets."""


def _validate_key(key: bytes, label: str = "key") -> bytes:
    if not isinstance(key, (bytes, bytearray)):
        raise CryptoError(f"Invalid {label} type; expected bytes.")
    raw = bytes(key)
    if len(raw) != KEY_BYTE_LENGTH:
        raise CryptoError(f"Invalid {label} length; expected {KEY_BYTE_LENGTH} bytes.")
    return raw


def _get_default_encryption_key() -> bytes:
    from app.config.settings import settings

    return settings.field_encryption_key_bytes


def _get_default_blind_index_key() -> bytes:
    from app.config.settings import settings

    return settings.blind_index_key_bytes


def _resolve_key_ring(
    *,
    key: Optional[bytes] = None,
    keys: Optional[Mapping[str, bytes]] = None,
    version: str = ACTIVE_KEY_VERSION,
) -> Mapping[str, bytes]:
    if key is not None and keys is not None:
        raise CryptoError("Provide either 'key' or 'keys', not both.")
    if keys is not None:
        if not keys:
            raise CryptoError("Key ring must not be empty.")
        return {ver: _validate_key(val, f"key[{ver}]") for ver, val in keys.items()}
    raw = _validate_key(key if key is not None else _get_default_encryption_key(), "encryption key")
    return {version: raw}


def encrypt_field(
    plaintext: str,
    *,
    key: Optional[bytes] = None,
    keys: Optional[Mapping[str, bytes]] = None,
    version: str = ACTIVE_KEY_VERSION,
    associated_data: Optional[bytes] = None,
) -> str:
    """Encrypt a UTF-8 string using AES-256-GCM and return versioned ciphertext."""
    if not isinstance(plaintext, str):
        raise CryptoError("Plaintext must be a string.")
    if not _VERSION_PATTERN.match(version):
        raise CryptoError("Invalid key version identifier.")

    key_ring = _resolve_key_ring(key=key, keys=keys, version=version)
    if version not in key_ring:
        raise CryptoError("Requested encryption key version is not available.")

    active_key = key_ring[version]
    nonce = os.urandom(NONCE_BYTE_LENGTH)
    aesgcm = AESGCM(active_key)
    ciphertext_and_tag = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), associated_data)
    payload = base64.urlsafe_b64encode(nonce + ciphertext_and_tag).decode("ascii")
    return f"{version}:{payload}"


def decrypt_field(
    token: str,
    *,
    key: Optional[bytes] = None,
    keys: Optional[Mapping[str, bytes]] = None,
    associated_data: Optional[bytes] = None,
) -> str:
    """Decrypt a versioned AES-256-GCM ciphertext token back into a UTF-8 string."""
    if not isinstance(token, str) or ":" not in token:
        raise CryptoError("Malformed encrypted field token.")

    version, payload = token.split(":", 1)
    if not _VERSION_PATTERN.match(version) or not payload:
        raise CryptoError("Malformed encrypted field token.")

    # When only a single key is supplied, register it under the active version;
    # callers verifying an explicit key against a matching version get strict verification.
    key_ring = _resolve_key_ring(key=key, keys=keys, version=ACTIVE_KEY_VERSION)
    if version not in key_ring:
        raise CryptoError("Encrypted field key version is unknown.")

    try:
        raw = base64.b64decode(
            payload.replace("-", "+").replace("_", "/").encode("ascii"),
            validate=True,
        )
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise CryptoError("Encrypted field payload is not valid base64.") from exc

    # Minimum length: 12-byte nonce + 16-byte GCM tag
    if len(raw) < NONCE_BYTE_LENGTH + 16:
        raise CryptoError("Encrypted field payload is truncated.")

    nonce = raw[:NONCE_BYTE_LENGTH]
    ciphertext_and_tag = raw[NONCE_BYTE_LENGTH:]
    aesgcm = AESGCM(key_ring[version])
    try:
        plaintext_bytes = aesgcm.decrypt(nonce, ciphertext_and_tag, associated_data)
    except InvalidTag as exc:
        raise CryptoError("Encrypted field failed integrity verification.") from exc

    try:
        return plaintext_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CryptoError("Decrypted payload is not valid UTF-8.") from exc


def normalize_phone(phone: str) -> str:
    """
    Normalize a phone number before blind-indexing or storage:
    - strips spaces, hyphens, parentheses, and dots
    - strips an optional leading '+'
    - requires 10 to 15 ASCII digits
    """
    if not isinstance(phone, str):
        raise CryptoError("Phone number must be a string.")
    cleaned = _PHONE_STRIP_PATTERN.sub("", phone.strip())
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]
    if not _PHONE_CANONICAL_PATTERN.match(cleaned):
        raise CryptoError("Phone number must contain 10 to 15 digits.")
    return cleaned


def compute_blind_index(value: str, *, key: Optional[bytes] = None) -> str:
    """Compute a deterministic HMAC-SHA256 hex digest using the dedicated blind-index key."""
    if not isinstance(value, str):
        raise CryptoError("Blind index input must be a string.")
    raw_key = _validate_key(
        key if key is not None else _get_default_blind_index_key(),
        "blind index key",
    )
    return hmac.new(raw_key, value.encode("utf-8"), hashlib.sha256).hexdigest()


def phone_blind_index(phone: str, *, key: Optional[bytes] = None) -> str:
    """Compute a stable HMAC-SHA256 blind index for a normalized phone number."""
    return compute_blind_index(normalize_phone(phone), key=key)
