"""
Audit Log Data Model and Pydantic Schemas for HarvestHub New Dashboard.
Records administrative and operational actions with automated metadata sanitization.
"""
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from pydantic import Field, field_validator
from app.schemas.common import MongoBaseModel, PyObjectId

# Blacklist of sensitive keys never to be stored in audit logs
SENSITIVE_KEYS = {"password", "token", "secret", "private_key", "credentials", "auth"}


def sanitize_dict(d: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively scrub sensitive keys from metadata dictionaries."""
    sanitized: Dict[str, Any] = {}
    for k, v in d.items():
        if any(sens in k.lower() for sens in SENSITIVE_KEYS):
            sanitized[k] = "[REDACTED]"
        elif isinstance(v, dict):
            sanitized[k] = sanitize_dict(v)
        elif isinstance(v, list):
            sanitized[k] = [
                sanitize_dict(item) if isinstance(item, dict) else item
                for item in v
            ]
        else:
            sanitized[k] = v
    return sanitized


class AuditLogBase(MongoBaseModel):
    """Core attributes of an audit log entry."""

    actorId: str = Field(..., min_length=1, max_length=100, description="Actor user ID or 'system'")
    actorRole: str = Field(default="system", max_length=50, description="Actor role (admin, farmer, system)")
    action: str = Field(..., min_length=2, max_length=100, description="Action code (e.g. CREATE, UPDATE, DELETE)")
    targetType: str = Field(..., min_length=2, max_length=50, description="Target entity type")
    targetId: Optional[str] = Field(default=None, max_length=100, description="Target entity ID")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Sanitized event metadata")
    ipAddress: Optional[str] = Field(default=None, max_length=45, description="Client IP address")

    @field_validator("metadata")
    @classmethod
    def sanitize_metadata(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        """Automatically redact sensitive fields."""
        if not v:
            return {}
        return sanitize_dict(v)


class AuditLogCreate(AuditLogBase):
    """Schema for inserting a new audit log record."""
    pass


class AuditLogInDB(AuditLogBase):
    """Audit log document stored in MongoDB."""

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    createdAt: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AuditLogResponse(AuditLogBase):
    """Audit log representation returned to client APIs."""

    id: str = Field(..., description="Unique audit log ID")
    createdAt: datetime
