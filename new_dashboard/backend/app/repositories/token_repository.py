"""
Single-Use Verification & Password Reset / Admin Invite Token Repositories.

Security guarantees:
- Only SHA-256 token_hash is stored; raw tokens are never persisted.
- Atomic single-use consumption prevents race-condition replays.
"""
from datetime import timedelta
from typing import Optional, Sequence, Union

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo import ReturnDocument

from app.schemas.auth_token import (
    EMAIL_VERIFICATION_PROJECTION,
    PASSWORD_RESET_PROJECTION,
    EmailVerificationTokenInDB,
    PasswordResetTokenInDB,
    PasswordTokenPurpose,
)
from app.schemas.common import from_mongo_doc, utc_now


def _parse_oid(value: Union[str, ObjectId]) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and ObjectId.is_valid(value.strip()):
        return ObjectId(value.strip())
    raise ValueError("Invalid user_id: must be a valid ObjectId.")


class VerificationTokenRepository:
    """Repository for single-use 24h email verification tokens."""

    def __init__(self, collection: AsyncIOMotorCollection) -> None:
        if collection is None:
            raise ValueError("collection must not be None.")
        self._collection = collection

    async def issue_token(
        self,
        *,
        user_id: Union[str, ObjectId],
        token_hash: str,
        ttl_hours: int = 24,
    ) -> EmailVerificationTokenInDB:
        oid = _parse_oid(user_id)
        now = utc_now()
        await self._collection.update_many(
            {"user_id": oid, "used_at": None},
            {"$set": {"used_at": now}},
        )
        payload = {
            "user_id": oid,
            "token_hash": token_hash,
            "expires_at": now + timedelta(hours=ttl_hours),
            "used_at": None,
            "created_at": now,
        }
        result = await self._collection.insert_one(payload)
        doc = await self._collection.find_one(
            {"_id": result.inserted_id},
            EMAIL_VERIFICATION_PROJECTION,
        )
        if doc is None:
            raise RuntimeError("Issued verification token could not be retrieved.")
        return EmailVerificationTokenInDB.model_validate(from_mongo_doc(doc))

    async def consume_token(self, token_hash: str) -> Optional[EmailVerificationTokenInDB]:
        now = utc_now()
        doc = await self._collection.find_one_and_update(
            {"token_hash": token_hash, "used_at": None, "expires_at": {"$gt": now}},
            {"$set": {"used_at": now}},
            projection=EMAIL_VERIFICATION_PROJECTION,
            return_document=ReturnDocument.AFTER,
        )
        return EmailVerificationTokenInDB.model_validate(from_mongo_doc(doc)) if doc else None


class PasswordResetTokenRepository:
    """Repository for single-use password reset (1h) and admin invite (48h) tokens."""

    def __init__(self, collection: AsyncIOMotorCollection) -> None:
        if collection is None:
            raise ValueError("collection must not be None.")
        self._collection = collection

    async def issue_token(
        self,
        *,
        user_id: Union[str, ObjectId],
        token_hash: str,
        purpose: PasswordTokenPurpose,
        ttl_hours: int,
    ) -> PasswordResetTokenInDB:
        oid = _parse_oid(user_id)
        now = utc_now()
        await self._collection.update_many(
            {"user_id": oid, "purpose": purpose.value, "used_at": None},
            {"$set": {"used_at": now}},
        )
        payload = {
            "user_id": oid,
            "token_hash": token_hash,
            "purpose": purpose.value,
            "expires_at": now + timedelta(hours=ttl_hours),
            "used_at": None,
            "created_at": now,
        }
        result = await self._collection.insert_one(payload)
        doc = await self._collection.find_one(
            {"_id": result.inserted_id},
            PASSWORD_RESET_PROJECTION,
        )
        if doc is None:
            raise RuntimeError("Issued reset/invite token could not be retrieved.")
        return PasswordResetTokenInDB.model_validate(from_mongo_doc(doc))

    async def consume_token(
        self,
        token_hash: str,
        *,
        allowed_purposes: Optional[Sequence[PasswordTokenPurpose]] = None,
    ) -> Optional[PasswordResetTokenInDB]:
        now = utc_now()
        query = {"token_hash": token_hash, "used_at": None, "expires_at": {"$gt": now}}
        if allowed_purposes:
            query["purpose"] = {"$in": [p.value for p in allowed_purposes]}
        doc = await self._collection.find_one_and_update(
            query,
            {"$set": {"used_at": now}},
            projection=PASSWORD_RESET_PROJECTION,
            return_document=ReturnDocument.AFTER,
        )
        return PasswordResetTokenInDB.model_validate(from_mongo_doc(doc)) if doc else None
