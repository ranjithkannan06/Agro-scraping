"""
Audit Log Repository (collection: audit_logs).

Insert-only compliance ledger:
- NO update, delete, replace, or drop methods exist on this class.
- Every entry is validated via AuditLogCreate so PII/secret keys & values are rejected.
"""
from typing import List

from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo import DESCENDING

from app.schemas.audit_log import (
    AUDIT_LOG_PROJECTION,
    AuditLogCreate,
    AuditLogPrivateResponse,
)
from app.schemas.common import from_mongo_doc, utc_now


class AuditRepository:
    """Strictly append-only repository for audit logs (read queries allowed, mutations forbidden)."""

    def __init__(self, collection: AsyncIOMotorCollection) -> None:
        if collection is None:
            raise ValueError("collection must not be None.")
        self._collection = collection

    async def append(self, entry: AuditLogCreate) -> AuditLogPrivateResponse:
        if not isinstance(entry, AuditLogCreate):
            entry = AuditLogCreate.model_validate(entry)
        payload = entry.model_dump()
        payload["created_at"] = utc_now()
        result = await self._collection.insert_one(payload)
        doc = await self._collection.find_one({"_id": result.inserted_id}, AUDIT_LOG_PROJECTION)
        if doc is None:
            raise RuntimeError("Inserted audit log could not be retrieved.")
        return AuditLogPrivateResponse.model_validate(from_mongo_doc(doc))

    async def list_by_actor(
        self,
        actor_id: str,
        *,
        limit: int = 100,
        skip: int = 0,
    ) -> List[AuditLogPrivateResponse]:
        if limit < 1 or limit > 500:
            raise ValueError("limit must be between 1 and 500.")
        if skip < 0:
            raise ValueError("skip must be >= 0.")
        cursor = (
            self._collection.find({"actor_id": actor_id.strip()}, AUDIT_LOG_PROJECTION)
            .sort([("created_at", DESCENDING)])
            .skip(skip)
            .limit(limit)
        )
        docs = await cursor.to_list(length=limit)
        return [AuditLogPrivateResponse.model_validate(from_mongo_doc(d)) for d in docs]

    async def list_by_action(
        self,
        action: str,
        *,
        limit: int = 100,
        skip: int = 0,
    ) -> List[AuditLogPrivateResponse]:
        if limit < 1 or limit > 500:
            raise ValueError("limit must be between 1 and 500.")
        if skip < 0:
            raise ValueError("skip must be >= 0.")
        cursor = (
            self._collection.find({"action": action.strip()}, AUDIT_LOG_PROJECTION)
            .sort([("created_at", DESCENDING)])
            .skip(skip)
            .limit(limit)
        )
        docs = await cursor.to_list(length=limit)
        return [AuditLogPrivateResponse.model_validate(from_mongo_doc(d)) for d in docs]
