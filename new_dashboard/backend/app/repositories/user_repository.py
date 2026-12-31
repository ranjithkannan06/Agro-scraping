"""
User Repositories (collection: users).

Separation of duties:
- UserRepository: scoped auth/account lookups and updates; NO list-all method exists.
  Standard read methods use USER_PRIVATE_PROJECTION (never fetch password_hash).
- AdminUserRepository: separate admin-only read repository returning AdminUserView
  with strictly masked email and phone values (never fetches password_hash).
"""
from datetime import datetime, timedelta
from typing import Dict, List, Mapping, Optional, Tuple, Union

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo import DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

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
    UserRole,
)


class DuplicateEmailError(ValueError):
    """Raised when attempting to create a user with an already-registered email."""


def _parse_oid(value: Union[str, ObjectId]) -> ObjectId:
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and ObjectId.is_valid(value.strip()):
        return ObjectId(value.strip())
    raise ValueError("Invalid user_id: must be a valid ObjectId.")


class UserRepository:
    """User lookup and account-state repository (no list-all method exposed)."""

    def __init__(self, collection: AsyncIOMotorCollection) -> None:
        if collection is None:
            raise ValueError("collection must not be None.")
        self._collection = collection

    async def deletion_date(self, user_id):
        doc = await self._collection.find_one({"_id": _parse_oid(user_id)}, {"deletion_scheduled_for": 1})
        return doc.get("deletion_scheduled_for") if doc else None

    async def schedule_deletion(self, user_id, days):
        now = utc_now()
        await self._collection.update_one(
            {"_id": _parse_oid(user_id), "deleted_at": None, "deletion_scheduled_for": None},
            {"$set": {"deletion_scheduled_for": now + timedelta(days=days), "updated_at": now}},
        )
        return await self.deletion_date(user_id)

    async def cancel_deletion(self, user_id):
        now = utc_now()
        result = await self._collection.update_one(
            {"_id": _parse_oid(user_id), "deleted_at": None, "deletion_scheduled_for": {"$gt": now}},
            {"$unset": {"deletion_scheduled_for": ""}, "$set": {"updated_at": now}},
        )
        return bool(result.modified_count)

    async def expire_pending(self):
        now = utc_now()
        await self._collection.update_many(
            {"deletion_scheduled_for": {"$lte": now}, "deleted_at": None},
            {"$set": {"deleted_at": now, "updated_at": now, "is_active": False},
             "$inc": {"token_version": 1}},
        )

    async def claim_reveal(self, actor_id, limit):
        day = utc_now().strftime("%Y-%m-%d")
        # Atomic daily counter shared by all processes serving this administrator.
        used = {"$cond": [{"$eq": ["$reveal_day", day]}, {"$ifNull": ["$reveal_count", 0]}, 0]}
        result = await self._collection.find_one_and_update(
            {"_id": _parse_oid(actor_id), "deleted_at": None, "$expr": {"$lt": [used, limit]}},
            [{"$set": {"reveal_day": day, "reveal_count": {"$add": [used, 1]}}}],
            projection={"reveal_count": 1}, return_document=ReturnDocument.AFTER,
        )
        return limit - result["reveal_count"] if result else None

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
            "token_version": 0,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        try:
            result = await self._collection.insert_one(payload)
        except DuplicateKeyError as exc:
            raise DuplicateEmailError("An account with this email already exists.") from exc
        doc = await self._collection.find_one(
            {"_id": result.inserted_id, "deleted_at": None},
            USER_PRIVATE_PROJECTION,
        )
        if doc is None:
            raise RuntimeError("Created user could not be retrieved.")
        return UserPrivateResponse.model_validate(from_mongo_doc(doc))

    async def create_invited_admin(self, email: str) -> UserInDB:
        """Create an invited admin account without a password (must set via 48h invite link)."""
        now = utc_now()
        payload = {
            "email": normalize_email(email),
            "password_hash": None,
            "role": UserRole.ADMIN.value,
            "is_active": True,
            "email_verified": False,
            "failed_login_count": 0,
            "locked_until": None,
            "token_version": 0,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        try:
            result = await self._collection.insert_one(payload)
        except DuplicateKeyError as exc:
            raise DuplicateEmailError("An account with this email already exists.") from exc
        doc = await self._collection.find_one(
            {"_id": result.inserted_id, "deleted_at": None},
            USER_AUTH_PROJECTION,
        )
        if doc is None:
            raise RuntimeError("Invited admin could not be retrieved.")
        return UserInDB.model_validate(from_mongo_doc(doc))

    async def find_by_email(self, email: str) -> Optional[UserPrivateResponse]:
        normalized = normalize_email(email)
        doc = await self._collection.find_one(
            {"email": normalized, "deleted_at": None},
            USER_PRIVATE_PROJECTION,
        )
        return UserPrivateResponse.model_validate(from_mongo_doc(doc)) if doc else None

    async def find_auth_by_email(self, email: str) -> Optional[UserInDB]:
        """Dedicated email lookup including password_hash/token_version for auth flow."""
        normalized = normalize_email(email)
        doc = await self._collection.find_one(
            {"email": normalized, "deleted_at": None},
            USER_AUTH_PROJECTION,
        )
        return UserInDB.model_validate(from_mongo_doc(doc)) if doc else None

    async def find_auth_by_id(self, user_id: Union[str, ObjectId]) -> Optional[UserInDB]:
        """Dedicated ID lookup including role/is_active/token_version for request auth."""
        oid = _parse_oid(user_id)
        doc = await self._collection.find_one(
            {"_id": oid, "deleted_at": None},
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

    async def exists_super_admin(self) -> bool:
        doc = await self._collection.find_one(
            {"role": UserRole.SUPER_ADMIN.value},
            {"_id": 1},
        )
        return doc is not None

    async def mark_email_verified(self, user_id: Union[str, ObjectId]) -> Optional[UserInDB]:
        oid = _parse_oid(user_id)
        now = utc_now()
        doc = await self._collection.find_one_and_update(
            {"_id": oid, "deleted_at": None},
            {"$set": {"email_verified": True, "updated_at": now}},
            projection=USER_AUTH_PROJECTION,
            return_document=ReturnDocument.AFTER,
        )
        return UserInDB.model_validate(from_mongo_doc(doc)) if doc else None

    async def promote_to_super_admin_atomic(
        self,
        user_id: Union[str, ObjectId],
    ) -> Tuple[bool, Optional[UserInDB]]:
        """
        Promote verified user to super_admin ONLY if no super_admin exists.
        Protected at DB layer by unique partial index idx_users_single_super_admin_unique.
        """
        oid = _parse_oid(user_id)
        if await self.exists_super_admin():
            current = await self.find_auth_by_id(oid)
            return False, current

        now = utc_now()
        try:
            doc = await self._collection.find_one_and_update(
                {"_id": oid, "deleted_at": None, "email_verified": True, "is_active": True},
                {
                    "$set": {"role": UserRole.SUPER_ADMIN.value, "updated_at": now},
                    "$inc": {"token_version": 1},
                },
                projection=USER_AUTH_PROJECTION,
                return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            current = await self.find_auth_by_id(oid)
            return False, current

        if doc is None:
            return False, await self.find_auth_by_id(oid)
        return True, UserInDB.model_validate(from_mongo_doc(doc))

    async def record_failed_login(
        self,
        user_id: Union[str, ObjectId],
        *,
        max_attempts: int = 5,
        lockout_minutes: int = 15,
    ) -> Tuple[int, Optional[datetime]]:
        """
        Atomically increment failed_login_count and set locked_until when reaching max_attempts.
        If a previous lockout window has already expired, starts a fresh count from 1.
        """
        oid = _parse_oid(user_id)
        now = utc_now()
        lock_until_target = now + timedelta(minutes=lockout_minutes)

        # Reset counter first if a prior lockout window already expired
        await self._collection.update_one(
            {"_id": oid, "deleted_at": None, "locked_until": {"$lte": now}},
            {"$set": {"failed_login_count": 0, "locked_until": None, "updated_at": now}},
        )

        doc = await self._collection.find_one_and_update(
            {"_id": oid, "deleted_at": None},
            {"$inc": {"failed_login_count": 1}, "$set": {"updated_at": now}},
            projection=USER_AUTH_PROJECTION,
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            return 0, None

        count = int(doc.get("failed_login_count", 0))
        locked_until = doc.get("locked_until")
        if count >= max_attempts and locked_until is None:
            locked_doc = await self._collection.find_one_and_update(
                {"_id": oid, "deleted_at": None, "failed_login_count": {"$gte": max_attempts}},
                {"$set": {"locked_until": lock_until_target, "updated_at": now}},
                projection=USER_AUTH_PROJECTION,
                return_document=ReturnDocument.AFTER,
            )
            if locked_doc is not None:
                locked_until = locked_doc.get("locked_until")

        return count, locked_until

    async def reset_login_failures(
        self,
        user_id: Union[str, ObjectId],
        *,
        rehashed_password: Optional[str] = None,
    ) -> None:
        oid = _parse_oid(user_id)
        now = utc_now()
        updates: Dict[str, object] = {
            "failed_login_count": 0,
            "locked_until": None,
            "updated_at": now,
        }
        if rehashed_password is not None:
            updates["password_hash"] = rehashed_password
        await self._collection.update_one(
            {"_id": oid, "deleted_at": None},
            {"$set": updates},
        )

    async def update_password_and_bump_version(
        self,
        user_id: Union[str, ObjectId],
        new_password_hash: str,
        *,
        verify_email: bool = False,
    ) -> Optional[UserInDB]:
        oid = _parse_oid(user_id)
        now = utc_now()
        sets: Dict[str, object] = {
            "password_hash": new_password_hash,
            "failed_login_count": 0,
            "locked_until": None,
            "updated_at": now,
        }
        if verify_email:
            sets["email_verified"] = True
        doc = await self._collection.find_one_and_update(
            {"_id": oid, "deleted_at": None},
            {"$set": sets, "$inc": {"token_version": 1}},
            projection=USER_AUTH_PROJECTION,
            return_document=ReturnDocument.AFTER,
        )
        return UserInDB.model_validate(from_mongo_doc(doc)) if doc else None

    async def update_role_and_bump_version(
        self,
        user_id: Union[str, ObjectId],
        new_role: UserRole,
    ) -> Optional[UserInDB]:
        """Update role (customer <-> admin only) and bump token_version to invalidate JWTs."""
        if new_role == UserRole.SUPER_ADMIN:
            raise ValueError("Cannot assign super_admin via generic role update.")
        oid = _parse_oid(user_id)
        now = utc_now()
        doc = await self._collection.find_one_and_update(
            {"_id": oid, "deleted_at": None, "role": {"$ne": UserRole.SUPER_ADMIN.value}},
            {"$set": {"role": new_role.value, "updated_at": now}, "$inc": {"token_version": 1}},
            projection=USER_AUTH_PROJECTION,
            return_document=ReturnDocument.AFTER,
        )
        return UserInDB.model_validate(from_mongo_doc(doc)) if doc else None

    async def soft_delete(self, user_id: Union[str, ObjectId]) -> bool:
        oid = _parse_oid(user_id)
        now = utc_now()
        result = await self._collection.update_one(
            {"_id": oid, "deleted_at": None},
            {
                "$set": {"deleted_at": now, "is_active": False, "updated_at": now},
                "$inc": {"token_version": 1},
            },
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
