"""
Common Schema Types and Base Models for HarvestHub New Dashboard.
Provides:
- PyObjectId: ObjectId validation and serialization
- Money: Strict Decimal monetary field with 2-decimal rounding (ROUND_HALF_UP)
- MongoBaseModel: Base model with ObjectId and alias support
- Helper functions for BSON Decimal128 conversion
"""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Any, Dict, Optional, Union
from bson import ObjectId, Decimal128
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    BeforeValidator,
    PlainSerializer,
    WithJsonSchema,
)


def validate_object_id(v: Any) -> str:
    """Validate and normalize MongoDB ObjectId representation."""
    if isinstance(v, ObjectId):
        return str(v)
    if isinstance(v, str):
        if ObjectId.is_valid(v):
            return str(ObjectId(v))
        raise ValueError(f"Invalid ObjectId hex string: '{v}'")
    raise ValueError(f"Expected ObjectId or valid hex string, got: {type(v).__name__}")


PyObjectId = Annotated[
    str,
    BeforeValidator(validate_object_id),
    PlainSerializer(lambda v: str(v), return_type=str),
    WithJsonSchema({"type": "string", "pattern": "^[0-9a-fA-F]{24}$", "example": "507f1f77bcf86cd799439011"}),
]


def validate_money(v: Any) -> Decimal:
    """Validate and round monetary values strictly to 2 decimal places using ROUND_HALF_UP."""
    if v is None:
        raise ValueError("Money value cannot be None")
    if isinstance(v, Decimal128):
        d = v.to_decimal()
    elif isinstance(v, (int, float, str, Decimal)):
        d = Decimal(str(v))
    else:
        raise ValueError(f"Unsupported money type: {type(v).__name__}")

    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


Money = Annotated[
    Decimal,
    BeforeValidator(validate_money),
    PlainSerializer(lambda v: str(v), return_type=str),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+(\.\d{2})?$", "example": "150.00"}),
]


def to_bson_decimal(val: Union[Decimal, int, float, str]) -> Decimal128:
    """Convert Decimal or number to BSON Decimal128 for precise MongoDB persistence."""
    d = validate_money(val)
    return Decimal128(d)


def from_bson_decimal(val: Any) -> Decimal:
    """Extract Python Decimal from BSON Decimal128 or float."""
    return validate_money(val)


def to_mongo_doc(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Recursively transform a dict for MongoDB storage:
    - Replaces 'id' with '_id' (as ObjectId if valid hex)
    - Replaces Decimal with Decimal128
    """
    doc: Dict[str, Any] = {}
    for key, value in data.items():
        # Map id to _id
        out_key = "_id" if key == "id" else key
        if out_key == "_id" and isinstance(value, str) and ObjectId.is_valid(value):
            doc[out_key] = ObjectId(value)
        elif isinstance(value, Decimal):
            doc[out_key] = Decimal128(value)
        elif isinstance(value, dict):
            doc[out_key] = to_mongo_doc(value)
        elif isinstance(value, list):
            doc[out_key] = [
                to_mongo_doc(item) if isinstance(item, dict)
                else Decimal128(item) if isinstance(item, Decimal)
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
    - Replaces Decimal128 with Decimal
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
    """Base model for all MongoDB schemas."""

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        str_strip_whitespace=True,
    )


class TimeStampedModel(MongoBaseModel):
    """Base model providing UTC creation and update timestamps."""

    createdAt: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updatedAt: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
