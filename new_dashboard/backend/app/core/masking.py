"""
PII masking helpers for safe display in public and admin views.

Guarantees:
- Never reveals full phone numbers or email local parts.
- Rejects encrypted tokens (e.g. 'v1:...') so ciphertext prefixes are never echoed.
"""
import re
from typing import Optional

_ENCRYPTED_PREFIX_PATTERN = re.compile(r"^v[1-9][0-9]*:")
_NON_DIGIT_PATTERN = re.compile(r"\D+")


def mask_phone(phone: Optional[str]) -> Optional[str]:
    """
    Mask a plaintext phone number, preserving only the first 2 and last 2 digits.
    Examples:
      '9876543210' -> '98******10'
      '987654321'  -> '98*****21'
    """
    if phone is None:
        return None
    if not isinstance(phone, str):
        raise ValueError("Phone must be a string.")
    stripped = phone.strip()
    if not stripped:
        return None
    if _ENCRYPTED_PREFIX_PATTERN.match(stripped):
        raise ValueError("Cannot mask encrypted phone token; decrypt before masking.")

    digits = _NON_DIGIT_PATTERN.sub("", stripped)
    if not digits:
        return "***"
    if len(digits) <= 4:
        return "*" * len(digits)
    return f"{digits[:2]}{'*' * (len(digits) - 4)}{digits[-2:]}"


def mask_email(email: Optional[str]) -> Optional[str]:
    """
    Mask an email address, preserving only the first character of the local part and domain.
    Example:
      'ramesh.kumar@gmail.com' -> 'r***@gmail.com'
    """
    if email is None:
        return None
    if not isinstance(email, str):
        raise ValueError("Email must be a string.")
    cleaned = email.strip().lower()
    if not cleaned:
        return None
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.rsplit("@", 1)
    if not local or not domain:
        return "***"
    return f"{local[0]}***@{domain}"
