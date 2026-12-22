"""
Audit Log Data Model and Strict Pydantic v2 Schemas (collection: audit_logs).

Security guarantees:
- Append-only compliance log (no update/delete repository methods exist).
- Strict metadata validation REJECTS PII / secret key names and raw email/phone values.
- Masked email values may be stored ONLY under 'email_masked' / 'masked_email'.
- user_agent is truncated to 256 characters.
- extra fields are strictly forbidden.
"""
import re
from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import Field, field_validator

from app.schemas.common import PyObjectId, StrictBaseModel, ensure_utc, utc_now

MAX_AUDIT_USER_AGENT_LENGTH = 256

FORBIDDEN_METADATA_KEY_TOKENS = {
    "password",
    "passwd",
    "token",
    "secret",
    "private_key",
    "credentials",
    "authorization",
    "auth_header",
    "api_key",
    "encryption_key",
    "blind_index",
    "phone",
    "mobile",
    "phone_enc",
    "phone_bidx",
    "email",
    "full_name",
    "first_name",
    "last_name",
    "address",
    "village",
    "aadhaar",
    "aadhar",
    "pan",
    "ssn",
    "dob",
    "birth",
    "contact",
    "user_agent_raw",
}

ALLOWED_MASKED_KEYS = frozenset({"email_masked", "masked_email", "phone_masked"})

_MASKED_EMAIL_PATTERN = re.compile(r"^[a-z0-9]\*\*\*@[a-z0-9.-]+\.[a-z]{2,}$")
_MASKED_PHONE_PATTERN = re.compile(r"^(?:\d{2}\*+\d{2}|\*{1,4}|\*{3})$")
_EMAIL_VALUE_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_VALUE_PATTERN = re.compile(r"(?<!\w)(?:\+?\d[\d\s\-]{8,14}\d)(?!\w)")
_ISO_DATE_ONLY_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ENCRYPTED_TOKEN_PATTERN = re.compile(r"^v[1-9][0-9]*:[A-Za-z0-9_\-+=]{20,}$")
_MAX_METADATA_KEYS = 50
_MAX_METADATA_DEPTH = 4

AUDIT_LOG_PROJECTION = {
    "_id": 1,
    "actor_id": 1,
    "actor_role": 1,
    "action": 1,
    "target_type": 1,
    "target_id": 1,
    "ip": 1,
    "user_agent": 1,
    "metadata": 1,
    "created_at": 1,
}

AUDIT_LOG_PUBLIC_PROJECTION = {
    "_id": 1,
    "action": 1,
    "target_type": 1,
    "created_at": 1,
}


def _truncate_user_agent(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("user_agent must be a string.")
    cleaned = value.strip()
    return cleaned[:MAX_AUDIT_USER_AGENT_LENGTH] if cleaned else None


def _validate_masked_field(key_lower: str, value: Any) -> None:
    if value is None:
        return
    if not isinstance(value, str):
        raise ValueError(f"Masked metadata field '{key_lower}' must be a string.")
    if key_lower in ("email_masked", "masked_email"):
        if value != "***" and not _MASKED_EMAIL_PATTERN.match(value):
            raise ValueError(f"'{key_lower}' must contain an already-masked email value.")
    elif key_lower == "phone_masked":
        if not _MASKED_PHONE_PATTERN.match(value):
            raise ValueError("'phone_masked' must contain an already-masked phone value.")


def _validate_no_pii(obj: Any, depth: int = 0) -> Any:
    if depth > _MAX_METADATA_DEPTH:
        raise ValueError("metadata nesting depth exceeds maximum allowed.")
    if isinstance(obj, dict):
        if len(obj) > _MAX_METADATA_KEYS:
            raise ValueError(f"metadata cannot contain more than {_MAX_METADATA_KEYS} keys.")
        for key, value in obj.items():
            if not isinstance(key, str) or len(key) > 64:
                raise ValueError("metadata keys must be strings of at most 64 characters.")
            key_lower = key.lower()
            if key_lower in ALLOWED_MASKED_KEYS:
                _validate_masked_field(key_lower, value)
                continue
            if any(tok in key_lower for tok in FORBIDDEN_METADATA_KEY_TOKENS) or key_lower.endswith("_enc"):
                raise ValueError(f"Forbidden PII or secret key in audit metadata: '{key}'.")
            _validate_no_pii(value, depth + 1)
    elif isinstance(obj, list):
        if len(obj) > _MAX_METADATA_KEYS:
            raise ValueError("metadata list exceeds maximum allowed length.")
        for item in obj:
            _validate_no_pii(item, depth + 1)
    elif isinstance(obj, str):
        if len(obj) > 500:
            raise ValueError("metadata string values cannot exceed 500 characters.")
        if _EMAIL_VALUE_PATTERN.search(obj):
            raise ValueError("Email-like PII value is forbidden in audit metadata.")
        if _ENCRYPTED_TOKEN_PATTERN.match(obj):
            raise ValueError("Encrypted field token is forbidden in audit metadata.")
        for match in _PHONE_VALUE_PATTERN.finditer(obj):
            if not _ISO_DATE_ONLY_PATTERN.match(match.group(0)):
                raise ValueError("Phone-like PII value is forbidden in audit metadata.")
    elif obj is None or isinstance(obj, (bool, int, float)):
        return obj
    else:
        raise ValueError(f"Unsupported metadata value type: {type(obj).__name__}.")
    return obj


class AuditLogCreate(StrictBaseModel):
    """Schema for appending an audit log record."""

    actor_id: str = Field(..., min_length=1, max_length=100)
    actor_role: str = Field(..., min_length=2, max_length=32)
    action: str = Field(..., min_length=2, max_length=100)
    target_type: str = Field(..., min_length=2, max_length=50)
    target_id: Optional[str] = Field(default=None, max_length=100)
    ip: Optional[str] = Field(default=None, max_length=45)
    user_agent: Optional[str] = Field(default=None, max_length=MAX_AUDIT_USER_AGENT_LENGTH)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("user_agent", mode="before")
    @classmethod
    def truncate_user_agent(cls, v: Optional[str]) -> Optional[str]:
        return _truncate_user_agent(v)

    @field_validator("metadata")
    @classmethod
    def validate_metadata_has_no_pii(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        return _validate_no_pii(v)


class AuditLogInDB(AuditLogCreate):
    """Full immutable audit log document stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, v: datetime) -> datetime:
        return ensure_utc(v)


class AuditLogPublicResponse(StrictBaseModel):
    """Restricted audit summary (no actor/IP/metadata internals)."""

    id: str = Field(..., min_length=24, max_length=24)
    action: str
    target_type: str
    created_at: datetime


class AuditLogPrivateResponse(StrictBaseModel):
    """Full admin-scoped audit entry (metadata already verified PII-free)."""

    id: str = Field(..., min_length=24, max_length=24)
    actor_id: str
    actor_role: str
    action: str
    target_type: str
    target_id: Optional[str] = None
    ip: Optional[str] = None
    user_agent: Optional[str] = None
    metadata: Dict[str, Any]
    created_at: datetime
