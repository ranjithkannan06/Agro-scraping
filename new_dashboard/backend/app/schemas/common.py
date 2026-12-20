"""
Common Schema Types and Base Models for HarvestHub New Dashboard.

Provides:
- PyObjectId: strict MongoDB ObjectId validation and string serialization
- ExactDecimal: finite Decimal validation preserving exact precision for Decimal128 storage
- Money: Decimal rounded strictly to 2 decimal places (ROUND_HALF_UP)
- StrictBaseModel: forbids extra fields, trims whitespace, allows BSON types
- StrictTimestampedModel: UTC created_at / updated_at timestamps
- Recursive BSON conversion helpers preserving exact Decimal128 precision
"""
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Any, Dict, Union

from bson import Decimal128, ObjectId
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
)

EMAIL_REGEX = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")
PHONE_FORMAT_REGEX = re.compile(r"^\+?[0-9\s\-\(\)\.]{10,22}$")
ISO_DATE_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC."""
    if not isinstance(dt, datetime):
        raise ValueError(f"Expected datetime, got {type(dt).__name__}")
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_email(value: Any) -> str:
    """Trim, lowercase, and strictly validate an email address."""
    if not isinstance(value, str):
        raise ValueError("Email must be a string.")
    cleaned = value.strip().lower()
    if not cleaned or len(cleaned) > 254 or not EMAIL_REGEX.match(cleaned):
        raise ValueError("Invalid email address format.")
    return cleaned


def validate_object_id(v: Any) -> str:
    """Validate and normalize MongoDB ObjectId representation."""
    if isinstance(v, ObjectId):
        return str(v)
    if isinstance(v, str):
        stripped = v.strip()
        if ObjectId.is_valid(stripped):
            return str(ObjectId(stripped))
        raise ValueError(f"Invalid ObjectId hex string: '{stripped}'")
    raise ValueError(f"Expected ObjectId or valid hex string, got: {type(v).__name__}")


PyObjectId = Annotated[
    str,
    BeforeValidator(validate_object_id),
    PlainSerializer(lambda v: str(v), return_type=str),
    WithJsonSchema({"type": "string", "pattern": "^[0-9a-fA-F]{24}$", "example": "507f1f77bcf86cd799439011"}),
]


def parse_exact_decimal(v: Any) -> Decimal:
    """Parse a finite Decimal from Decimal128, Decimal, int, float, or str without losing precision."""
    if v is None or isinstance(v, bool):
        raise ValueError("Decimal value cannot be None or bool.")
    if isinstance(v, Decimal128):
        d = v.to_decimal()
    elif isinstance(v, Decimal):
        d = v
    elif isinstance(v, (int, float, str)):
        try:
            d = Decimal(str(v).strip())
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"Invalid decimal value: {v!r}") from exc
    else:
        raise ValueError(f"Unsupported decimal type: {type(v).__name__}")

    if not d.is_finite():
        raise ValueError("Decimal value must be finite (NaN/Infinity forbidden).")
    return d


ExactDecimal = Annotated[
    Decimal,
    BeforeValidator(parse_exact_decimal),
    PlainSerializer(lambda v: str(v), return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+(\.\d+)?$", "example": "2.3"}),
]


def validate_money(v: Any) -> Decimal:
    """Validate and round monetary values strictly to 2 decimal places using ROUND_HALF_UP."""
    d = parse_exact_decimal(v)
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


Money = Annotated[
    Decimal,
    BeforeValidator(validate_money),
    PlainSerializer(lambda v: str(v), return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+(\.\d{2})?$", "example": "150.00"}),
]


def to_bson_decimal(val: Union[Decimal, Decimal128, int, float, str]) -> Decimal128:
    """Convert numeric input to BSON Decimal128 preserving exact finite precision."""
    return Decimal128(parse_exact_decimal(val))


def from_bson_decimal(val: Any) -> Decimal:
    """Extract Python Decimal from BSON Decimal128 or numeric input without losing precision."""
    return parse_exact_decimal(val)


def to_mongo_doc(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Recursively transform a dict for MongoDB storage:
    - Replaces 'id' with '_id' (as ObjectId if valid hex)
    - Replaces Decimal with Decimal128 (exact precision preserved)
    - Converts pure date objects to UTC midnight datetime (BSON compatible)
    """
    doc: Dict[str, Any] = {}
    for key, value in data.items():
        out_key = "_id" if key == "id" else key
        if out_key == "_id" and isinstance(value, str) and ObjectId.is_valid(value):
            doc[out_key] = ObjectId(value)
        elif isinstance(value, Decimal):
            doc[out_key] = Decimal128(value)
        elif isinstance(value, date) and not isinstance(value, datetime):
            doc[out_key] = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
        elif isinstance(value, dict):
            doc[out_key] = to_mongo_doc(value)
        elif isinstance(value, list):
            doc[out_key] = [
                to_mongo_doc(item) if isinstance(item, dict)
                else Decimal128(item) if isinstance(item, Decimal)
                else datetime(item.year, item.month, item.day, tzinfo=timezone.utc)
                if isinstance(item, date) and not isinstance(item, datetime)
                else item
                for item in value
            ]
        else:
            doc[out_key] = value
    return doc


def from_mongo_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    """
    Recursively transform a MongoDB document into a Pydantic-friendly dict:
    - Replaces '_id' with 'id' (as str)
    - Converts ObjectId to str
    - Converts Decimal128 to exact Python Decimal
    """
    data: Dict[str, Any] = {}
    for key, value in doc.items():
        out_key = "id" if key == "_id" else key
        if isinstance(value, ObjectId):
            data[out_key] = str(value)
        elif isinstance(value, Decimal128):
            data[out_key] = value.to_decimal()
        elif isinstance(value, dict):
            data[out_key] = from_mongo_doc(value)
        elif isinstance(value, list):
            data[out_key] = [
                from_mongo_doc(item) if isinstance(item, dict)
                else item.to_decimal() if isinstance(item, Decimal128)
                else str(item) if isinstance(item, ObjectId)
                else item
                for item in value
            ]
        else:
            data[out_key] = value
    return data


class MongoBaseModel(BaseModel):
    """Legacy base model retained for untouched Phase 0 scaffolding schemas."""

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        str_strip_whitespace=True,
    )


class TimeStampedModel(MongoBaseModel):
    """Legacy camelCase timestamp base retained for untouched Phase 0 scaffolding schemas."""

    createdAt: datetime = Field(default_factory=utc_now)
    updatedAt: datetime = Field(default_factory=utc_now)


class StrictBaseModel(BaseModel):
    """Phase 1 strict base model: forbids extra fields and trims strings."""

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        arbitrary_types_allowed=True,
        str_strip_whitespace=True,
    )


class StrictTimestampedModel(StrictBaseModel):
    """Phase 1 snake_case UTC timestamp base model."""

    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
