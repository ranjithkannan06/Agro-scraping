"""
Refresh Token Repository (collection: refresh_tokens).

Security guarantees:
- Stores SHA-256 token_hash only (never raw tokens).
- Atomic token rotation: presenting a revoked or already-rotated token revokes
  the entire token family immediately to mitigate refresh token theft.
"""
from datetime import datetime
from typing import Literal, Optional, Tuple, Union

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo import ReturnDocument

from app.schemas.common import from_mongo_doc, utc_now
from app.schemas.refresh_token import (
    REFRESH_TOKEN_AUTH_PROJECTION,
    REFRESH_TOKEN_PUBLIC_PROJECTION,
    RefreshTokenCreate,
    RefreshTokenInDB,
    RefreshTokenPublicResponse,
)

RotateOutcome = Literal["rotated", "reuse_detected", "expired", "invalid"]


def _parse_oid(value: Union[str, ObjectId]) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and ObjectId.is_valid(value.strip()):
        return ObjectId(value.strip())
    raise ValueError("Invalid user_id: must be a valid ObjectId.")


class RefreshTokenRepository:
    """Repository for hashed refresh tokens, session rotation, and family revocation."""

    def __init__(self, collection: AsyncIOMotorCollection) -> None:
        if collection is None:
            raise ValueError("collection must not be None.")
        self._collection = collection

    async def create_token(self, data: RefreshTokenCreate) -> RefreshTokenPublicResponse:
        if not isinstance(data, RefreshTokenCreate):
            data = RefreshTokenCreate.model_validate(data)
        now = utc_now()
        payload = {
            "user_id": _parse_oid(data.user_id),
            "token_hash": data.token_hash,
            "family_id": data.family_id,
            "expires_at": data.expires_at,
            "revoked_at": None,
            "replaced_by": None,
            "created_at": now,
            "user_agent": data.user_agent,
        }
        result = await self._collection.insert_one(payload)
        doc = await self._collection.find_one(
            {"_id": result.inserted_id},
            REFRESH_TOKEN_PUBLIC_PROJECTION,
        )
        if doc is None:
            raise RuntimeError("Inserted refresh token could not be retrieved.")
        return RefreshTokenPublicResponse.model_validate(from_mongo_doc(doc))

    async def find_by_hash(self, token_hash: str) -> Optional[RefreshTokenInDB]:
        doc = await self._collection.find_one(
            {"token_hash": token_hash},
            REFRESH_TOKEN_AUTH_PROJECTION,
        )
        return RefreshTokenInDB.model_validate(from_mongo_doc(doc)) if doc else None

    async def rotate_token(
        self,
        *,
        old_token_hash: str,
        new_token_hash: str,
        expires_at: datetime,
        user_agent: Optional[str] = None,
    ) -> Tuple[RotateOutcome, Optional[RefreshTokenInDB]]:
        """
        Atomically consume an active refresh token and issue its successor in the same family.
        If the token was already revoked or replaced, revokes the entire family and returns
        ('reuse_detected', existing_token).
        """
        now = utc_now()
        claimed = await self._collection.find_one_and_update(
            {
                "token_hash": old_token_hash,
                "revoked_at": None,
                "replaced_by": None,
                "expires_at": {"$gt": now},
            },
            {
                "$set": {
                    "revoked_at": now,
                    "replaced_by": new_token_hash,
                }
            },
            projection=REFRESH_TOKEN_AUTH_PROJECTION,
            return_document=ReturnDocument.AFTER,
        )
        if claimed is not None:
            claimed_model = RefreshTokenInDB.model_validate(from_mongo_doc(claimed))
            await self.create_token(
                RefreshTokenCreate(
                    user_id=claimed_model.user_id,
                    token_hash=new_token_hash,
                    family_id=claimed_model.family_id,
                    expires_at=expires_at,
                    user_agent=user_agent,
                )
            )
            return "rotated", claimed_model

        existing = await self.find_by_hash(old_token_hash)
        if existing is None:
            return "invalid", None

        if existing.revoked_at is not None or existing.replaced_by is not None:
            await self.revoke_family(existing.family_id)
            return "reuse_detected", existing

        if existing.expires_at <= now:
            return "expired", existing

        return "invalid", existing

    async def revoke_family(self, family_id: str) -> int:
        if not family_id:
            return 0
        now = utc_now()
        result = await self._collection.update_many(
            {"family_id": family_id, "revoked_at": None},
            {"$set": {"revoked_at": now}},
        )
        return int(result.modified_count)

    async def revoke_user_sessions(self, user_id: Union[str, ObjectId]) -> int:
        oid = _parse_oid(user_id)
        now = utc_now()
        result = await self._collection.update_many(
            {"user_id": oid, "revoked_at": None},
            {"$set": {"revoked_at": now}},
        )
        return int(result.modified_count)
