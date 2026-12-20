"""
User Repositories (collection: users).

Separation of duties:
- UserRepository: scoped lookup by email or user_id only. NO list-all method exists.
  Standard read methods use USER_PRIVATE_PROJECTION (never fetch password_hash).
- AdminUserRepository: separate admin-only read repository returning AdminUserView
  with strictly masked email and phone values (never fetches password_hash).
"""
from typing import Dict, List, Mapping, Optional, Union

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo import DESCENDING

from app.core.crypto import decrypt_field
from app.core.masking import mask_email, mask_phone
from app.schemas.common import from_mongo_doc, normalize_email, utc_now
from app.schemas.profile import PROFILE_MASKED_PROJECTION
from app.schemas.user import (
    USER_ADMIN_PROJECTION,
    USER_AUTH_PROJECTION,
    USER_PRIVATE_PROJECTION,
    AdminUserView,
    UserCreate,
    UserInDB,
    UserPrivateResponse,
)


def _parse_oid(value: Union[str, ObjectId]) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and ObjectId.is_valid(value.strip()):
        return ObjectId(value.strip())
    raise ValueError("Invalid user_id: must be a valid ObjectId.")


class UserRepository:
    """User lookup and creation repository (no list-all method exposed)."""

    def __init__(self, collection: AsyncIOMotorCollection) -> None:
        if collection is None:
            raise ValueError("collection must not be None.")
        self._collection = collection

    async def create(self, data: UserCreate) -> UserPrivateResponse:
        if not isinstance(data, UserCreate):
            data = UserCreate.model_validate(data)
        now = utc_now()
        payload = {
            "email": normalize_email(data.email),
            "password_hash": data.password_hash,
            "role": data.role.value,
            "is_active": True,
            "email_verified": False,
            "failed_login_count": 0,
            "locked_until": None,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        result = await self._collection.insert_one(payload)
        doc = await self._collection.find_one(
            {"_id": result.inserted_id, "deleted_at": None},
            USER_PRIVATE_PROJECTION,
        )
        if doc is None:
            raise RuntimeError("Created user could not be retrieved.")
        return UserPrivateResponse.model_validate(from_mongo_doc(doc))

    async def find_by_email(self, email: str) -> Optional[UserPrivateResponse]:
        normalized = normalize_email(email)
        doc = await self._collection.find_one(
            {"email": normalized, "deleted_at": None},
            USER_PRIVATE_PROJECTION,
        )
        return UserPrivateResponse.model_validate(from_mongo_doc(doc)) if doc else None

    async def find_auth_by_email(self, email: str) -> Optional[UserInDB]:
        """Dedicated email lookup including password_hash for future auth layer only."""
        normalized = normalize_email(email)
        doc = await self._collection.find_one(
            {"email": normalized, "deleted_at": None},
            USER_AUTH_PROJECTION,
        )
        return UserInDB.model_validate(from_mongo_doc(doc)) if doc else None

    async def find_by_id(self, user_id: Union[str, ObjectId]) -> Optional[UserPrivateResponse]:
        oid = _parse_oid(user_id)
        doc = await self._collection.find_one(
            {"_id": oid, "deleted_at": None},
            USER_PRIVATE_PROJECTION,
        )
        return UserPrivateResponse.model_validate(from_mongo_doc(doc)) if doc else None

    async def soft_delete(self, user_id: Union[str, ObjectId]) -> bool:
        oid = _parse_oid(user_id)
        now = utc_now()
        result = await self._collection.update_one(
            {"_id": oid, "deleted_at": None},
            {"$set": {"deleted_at": now, "is_active": False, "updated_at": now}},
        )
        return result.modified_count == 1


class AdminUserRepository:
    """Admin-scoped read-only user repository returning masked AdminUserView records only."""

    def __init__(
        self,
        users_collection: AsyncIOMotorCollection,
        profiles_collection: Optional[AsyncIOMotorCollection] = None,
        *,
        encryption_key: Optional[bytes] = None,
        encryption_keys: Optional[Mapping[str, bytes]] = None,
    ) -> None:
        if users_collection is None:
            raise ValueError("users_collection must not be None.")
        self._users = users_collection
        self._profiles = profiles_collection
        self._enc_key = encryption_key
        self._enc_keys = encryption_keys

    async def _load_masked_phones(self, owner_ids: List[ObjectId]) -> Dict[str, str]:
        if self._profiles is None or not owner_ids:
            return {}
        cursor = self._profiles.find(
            {"owner_id": {"$in": owner_ids}, "deleted_at": None},
            PROFILE_MASKED_PROJECTION,
        )
        docs = await cursor.to_list(length=len(owner_ids))
        result: Dict[str, str] = {}
        for doc in docs:
            enc = doc.get("phone_enc")
            if enc:
                plain = decrypt_field(enc, key=self._enc_key, keys=self._enc_keys)
                masked = mask_phone(plain)
                if masked:
                    result[str(doc["owner_id"])] = masked
        return result

    @staticmethod
    def _to_admin_view(doc: dict, phone_masked: Optional[str]) -> AdminUserView:
        data = from_mongo_doc(doc)
        return AdminUserView(
            id=data["id"],
            email_masked=mask_email(data["email"]) or "***",
            phone_masked=phone_masked,
            role=data["role"],
            is_active=data["is_active"],
            email_verified=data["email_verified"],
            failed_login_count=data["failed_login_count"],
            locked_until=data.get("locked_until"),
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            deleted_at=data.get("deleted_at"),
        )

    async def list_users(
        self,
        *,
        include_deleted: bool = False,
        limit: int = 100,
        skip: int = 0,
    ) -> List[AdminUserView]:
        if limit < 1 or limit > 500:
            raise ValueError("limit must be between 1 and 500.")
        if skip < 0:
            raise ValueError("skip must be >= 0.")
        query = {} if include_deleted else {"deleted_at": None}
        cursor = (
            self._users.find(query, USER_ADMIN_PROJECTION)
            .sort([("created_at", DESCENDING)])
            .skip(skip)
            .limit(limit)
        )
        docs = await cursor.to_list(length=limit)
        owner_ids = [d["_id"] for d in docs]
        masked_phones = await self._load_masked_phones(owner_ids)
        return [self._to_admin_view(d, masked_phones.get(str(d["_id"]))) for d in docs]

    async def get_user(
        self,
        user_id: Union[str, ObjectId],
        *,
        include_deleted: bool = False,
    ) -> Optional[AdminUserView]:
        oid = _parse_oid(user_id)
        query = {"_id": oid} if include_deleted else {"_id": oid, "deleted_at": None}
        doc = await self._users.find_one(query, USER_ADMIN_PROJECTION)
        if doc is None:
            return None
        masked_phones = await self._load_masked_phones([oid])
        return self._to_admin_view(doc, masked_phones.get(str(oid)))
