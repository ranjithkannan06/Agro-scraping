"""
Ownership-Enforced Base Repository.

Every query, update, and soft-delete operation automatically merges:
    {"owner_id": self._owner_id, "deleted_at": None}

No method accepts a filter or update payload that can override owner_id,
bypass soft-deletion, or inject logical operators ($or, $and, $nor, $where, $expr).
Every read requires an explicit inclusion projection.
Hard deletes are intentionally omitted; use soft_delete_one().
"""
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo import ReturnDocument

from app.schemas.common import from_mongo_doc, to_mongo_doc, utc_now

_FORBIDDEN_FILTER_KEYS = frozenset({
    "owner_id",
    "deleted_at",
    "$or",
    "$and",
    "$nor",
    "$where",
    "$expr",
    "$function",
})

_FORBIDDEN_UPDATE_KEYS = frozenset({
    "_id",
    "id",
    "owner_id",
    "deleted_at",
})

_FORBIDDEN_INSERT_KEYS = frozenset({
    "_id",
    "id",
    "owner_id",
    "deleted_at",
})


class OwnershipViolationError(ValueError):
    """Raised when a caller attempts to override owner_id, deleted_at, or inject unsafe operators."""


def _parse_object_id(value: Union[str, ObjectId], label: str = "id") -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and ObjectId.is_valid(value.strip()):
        return ObjectId(value.strip())
    raise ValueError(f"Invalid {label}: must be a valid ObjectId.")


def _assert_safe_filter(extra_filter: Mapping[str, Any]) -> None:
    for key, value in extra_filter.items():
        if not isinstance(key, str):
            raise OwnershipViolationError("Filter keys must be strings.")
        if key in _FORBIDDEN_FILTER_KEYS:
            raise OwnershipViolationError(f"Filter key '{key}' is forbidden; ownership is enforced automatically.")
        if isinstance(value, Mapping):
            _assert_safe_filter(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, Mapping):
                    _assert_safe_filter(item)


def _assert_safe_update(update_fields: Mapping[str, Any]) -> None:
    for key in update_fields.keys():
        if not isinstance(key, str):
            raise OwnershipViolationError("Update keys must be strings.")
        if key in _FORBIDDEN_UPDATE_KEYS:
            raise OwnershipViolationError(f"Update field '{key}' cannot be modified.")
        if key.startswith("$") or "." in key:
            raise OwnershipViolationError(f"Unsafe update operator or dotted path '{key}' is forbidden.")


def _assert_safe_insert(document: Mapping[str, Any]) -> None:
    for key in document.keys():
        if not isinstance(key, str):
            raise OwnershipViolationError("Insert keys must be strings.")
        if key in _FORBIDDEN_INSERT_KEYS:
            raise OwnershipViolationError(
                f"Field '{key}' cannot be supplied in insert payload; managed by repository."
            )
        if key.startswith("$"):
            raise OwnershipViolationError(f"MongoDB operator key '{key}' is forbidden in insert payload.")


def _validate_inclusion_projection(projection: Optional[Mapping[str, int]]) -> Dict[str, int]:
    if not projection:
        raise ValueError("An explicit non-empty inclusion projection is required.")
    validated: Dict[str, int] = {}
    for field, flag in projection.items():
        if field == "_id" and flag in (0, 1):
            validated[field] = flag
        elif flag == 1:
            validated[field] = 1
        else:
            raise ValueError(
                f"Projection must be an explicit inclusion projection (field '{field}' has flag {flag!r})."
            )
    if not any(v == 1 for v in validated.values()):
        raise ValueError("Projection must include at least one field.")
    return validated


class OwnedRepository:
    """Base repository strictly scoped to a single authenticated owner_id."""

    _default_projection: Optional[Mapping[str, int]] = None

    def __init__(self, collection: AsyncIOMotorCollection, owner_id: Union[str, ObjectId]) -> None:
        if collection is None:
            raise ValueError("collection must not be None.")
        self._collection = collection
        self._owner_id: ObjectId = _parse_object_id(owner_id, "owner_id")

    @property
    def owner_id(self) -> str:
        """Return string representation of the enforced owner_id."""
        return str(self._owner_id)

    def _scoped_filter(self, extra_filter: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        merged: Dict[str, Any] = {}
        if extra_filter is not None:
            _assert_safe_filter(extra_filter)
            merged.update(extra_filter)
        # Defense in depth: always overwrite ownership and soft-delete predicates last.
        merged["owner_id"] = self._owner_id
        merged["deleted_at"] = None
        return merged

    def _resolve_projection(self, projection: Optional[Mapping[str, int]]) -> Dict[str, int]:
        return _validate_inclusion_projection(projection if projection is not None else self._default_projection)

    async def find_one(
        self,
        doc_id: Optional[Union[str, ObjectId]] = None,
        *,
        filter: Optional[Mapping[str, Any]] = None,
        projection: Optional[Mapping[str, int]] = None,
    ) -> Optional[Dict[str, Any]]:
        query = self._scoped_filter(filter)
        if doc_id is not None:
            query["_id"] = _parse_object_id(doc_id, "doc_id")
        proj = self._resolve_projection(projection)
        doc = await self._collection.find_one(query, proj)
        return from_mongo_doc(doc) if doc is not None else None

    async def find_many(
        self,
        *,
        filter: Optional[Mapping[str, Any]] = None,
        projection: Optional[Mapping[str, int]] = None,
        sort: Optional[Sequence[Tuple[str, int]]] = None,
        limit: int = 100,
        skip: int = 0,
    ) -> List[Dict[str, Any]]:
        if limit < 1 or limit > 500:
            raise ValueError("limit must be between 1 and 500.")
        if skip < 0:
            raise ValueError("skip must be >= 0.")
        query = self._scoped_filter(filter)
        proj = self._resolve_projection(projection)
        cursor = self._collection.find(query, proj)
        if sort:
            cursor = cursor.sort(list(sort))
        cursor = cursor.skip(skip).limit(limit)
        docs = await cursor.to_list(length=limit)
        return [from_mongo_doc(doc) for doc in docs]

    async def count(self, *, filter: Optional[Mapping[str, Any]] = None) -> int:
        query = self._scoped_filter(filter)
        return await self._collection.count_documents(query)

    async def insert_one(
        self,
        document: Mapping[str, Any],
        *,
        projection: Optional[Mapping[str, int]] = None,
    ) -> Dict[str, Any]:
        _assert_safe_insert(document)
        now = utc_now()
        payload = to_mongo_doc(dict(document))
        payload["owner_id"] = self._owner_id
        payload["deleted_at"] = None
        payload.setdefault("created_at", now)
        payload.setdefault("updated_at", now)
        result = await self._collection.insert_one(payload)
        proj = self._resolve_projection(projection)
        inserted = await self._collection.find_one(
            {"_id": result.inserted_id, "owner_id": self._owner_id, "deleted_at": None},
            proj,
        )
        if inserted is None:
            raise RuntimeError("Inserted document could not be retrieved.")
        return from_mongo_doc(inserted)

    async def update_one(
        self,
        doc_id: Union[str, ObjectId],
        update_fields: Mapping[str, Any],
        *,
        projection: Optional[Mapping[str, int]] = None,
    ) -> Optional[Dict[str, Any]]:
        _assert_safe_update(update_fields)
        target_id = _parse_object_id(doc_id, "doc_id")
        query = self._scoped_filter({"_id": target_id})
        payload = to_mongo_doc(dict(update_fields))
        payload["updated_at"] = utc_now()
        proj = self._resolve_projection(projection)
        updated = await self._collection.find_one_and_update(
            query,
            {"$set": payload},
            projection=proj,
            return_document=ReturnDocument.AFTER,
        )
        return from_mongo_doc(updated) if updated is not None else None

    async def soft_delete_one(self, doc_id: Union[str, ObjectId]) -> bool:
        target_id = _parse_object_id(doc_id, "doc_id")
        query = self._scoped_filter({"_id": target_id})
        now = utc_now()
        result = await self._collection.update_one(
            query,
            {"$set": {"deleted_at": now, "updated_at": now}},
        )
        return result.modified_count == 1
