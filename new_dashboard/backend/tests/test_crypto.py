"""Unit tests for AES-256-GCM field encryption, HMAC-SHA256 blind indexing, and PII masking."""
import base64
import logging
import os

import pytest

from app.core.crypto import (
    CryptoError,
    compute_blind_index,
    decrypt_field,
    encrypt_field,
    normalize_phone,
    phone_blind_index,
)
from app.core.masking import mask_email, mask_phone


def _rand_key() -> bytes:
    return os.urandom(32)


def test_aes_gcm_round_trip_ascii_and_unicode():
    key = _rand_key()
    for plaintext in ("9876543210", "+919876543210", "அவரை புஸ்", ""):
        token = encrypt_field(plaintext, key=key)
        assert token.startswith("v1:")
        if plaintext:
            assert plaintext not in token
        assert decrypt_field(token, key=key) == plaintext


def test_same_plaintext_gives_different_ciphertext():
    key = _rand_key()
    t1 = encrypt_field("9876543210", key=key)
    t2 = encrypt_field("9876543210", key=key)
    assert t1 != t2
    assert decrypt_field(t1, key=key) == decrypt_field(t2, key=key) == "9876543210"


def test_tampered_ciphertext_fails():
    key = _rand_key()
    token = encrypt_field("9876543210", key=key)
    version, payload = token.split(":", 1)
    raw = bytearray(base64.urlsafe_b64decode(payload.encode("ascii")))
    raw[-1] ^= 0x01  # Flip a bit in GCM tag
    tampered = f"{version}:{base64.urlsafe_b64encode(bytes(raw)).decode('ascii')}"
    with pytest.raises(CryptoError):
        decrypt_field(tampered, key=key)


def test_tampered_nonce_and_truncated_token_fail():
    key = _rand_key()
    token = encrypt_field("9876543210", key=key)
    version, payload = token.split(":", 1)
    raw = bytearray(base64.urlsafe_b64decode(payload.encode("ascii")))
    raw[0] ^= 0xFF
    bad_nonce = f"{version}:{base64.urlsafe_b64encode(bytes(raw)).decode('ascii')}"
    with pytest.raises(CryptoError):
        decrypt_field(bad_nonce, key=key)

    with pytest.raises(CryptoError):
        decrypt_field("v1:AAAA", key=key)
    with pytest.raises(CryptoError):
        decrypt_field("no_version_prefix", key=key)


def test_wrong_key_and_key_length_fail():
    k1 = _rand_key()
    k2 = _rand_key()
    token = encrypt_field("9876543210", key=k1)
    with pytest.raises(CryptoError):
        decrypt_field(token, key=k2)
    with pytest.raises(CryptoError):
        encrypt_field("9876543210", key=b"short")
    with pytest.raises(CryptoError):
        decrypt_field(token, key=b"short")


def test_key_rotation_versioned_ring():
    k1 = _rand_key()
    k2 = _rand_key()
    ring_v1 = {"v1": k1}
    ring_both = {"v1": k1, "v2": k2}

    old_ct = encrypt_field("9876543210", keys=ring_v1, version="v1")
    new_ct = encrypt_field("9876543210", keys=ring_both, version="v2")
    assert old_ct.startswith("v1:")
    assert new_ct.startswith("v2:")

    assert decrypt_field(old_ct, keys=ring_both) == "9876543210"
    assert decrypt_field(new_ct, keys=ring_both) == "9876543210"
    with pytest.raises(CryptoError):
        decrypt_field(new_ct, keys=ring_v1)


def test_blind_index_stability_and_normalization():
    key = _rand_key()
    other_key = _rand_key()
    assert normalize_phone("98765 43210") == "9876543210"
    assert normalize_phone("+98765-43210") == "9876543210"
    assert normalize_phone("(98765) 432.10") == "9876543210"

    idx1 = phone_blind_index("9876543210", key=key)
    idx2 = phone_blind_index("+98765 43210", key=key)
    idx3 = phone_blind_index("9876543211", key=key)
    idx_other_key = phone_blind_index("9876543210", key=other_key)

    assert len(idx1) == 64
    assert idx1 == idx2
    assert idx1 != idx3
    assert idx1 != idx_other_key
    assert compute_blind_index("9876543210", key=key) == idx1
    assert "9876543210" not in idx1

    with pytest.raises(CryptoError):
        normalize_phone("12345")
    with pytest.raises(CryptoError):
        phone_blind_index("9876543210", key=b"bad")


def test_crypto_never_logs_plaintext_or_key(caplog):
    key = _rand_key()
    secret_phone = "9876543210"
    with caplog.at_level(logging.DEBUG):
        token = encrypt_field(secret_phone, key=key)
        assert decrypt_field(token, key=key) == secret_phone
        _ = phone_blind_index(secret_phone, key=key)
    assert secret_phone not in caplog.text
    assert base64.urlsafe_b64encode(key).decode("ascii") not in caplog.text


def test_masking_helpers():
    assert mask_phone("987654321") == "98*****21"
    assert mask_phone("9876543210") == "98******10"
    assert mask_phone("+91 98765 43210") == "91********10"
    assert mask_phone("1234") == "****"
    assert mask_phone(None) is None

    with pytest.raises(ValueError):
        mask_phone("v1:encryptedpayload")

    assert mask_email("ramesh@gmail.com") == "r***@gmail.com"
    assert mask_email("  Ramesh.Kumar@Gmail.COM ") == "r***@gmail.com"
    assert mask_email("a@example.org") == "a***@example.org"
    assert mask_email(None) is None
    assert mask_email("invalid-no-at") == "***"
