"""Core security helpers: field-level encryption, blind indexing, and masking."""
from app.core.crypto import (
    CryptoError,
    ACTIVE_KEY_VERSION,
    KEY_BYTE_LENGTH,
    encrypt_field,
    decrypt_field,
    normalize_phone,
    compute_blind_index,
    phone_blind_index,
)
from app.core.masking import mask_phone, mask_email

__all__ = [
    "CryptoError",
    "ACTIVE_KEY_VERSION",
    "KEY_BYTE_LENGTH",
    "encrypt_field",
    "decrypt_field",
    "normalize_phone",
    "compute_blind_index",
    "phone_blind_index",
    "mask_phone",
    "mask_email",
]
