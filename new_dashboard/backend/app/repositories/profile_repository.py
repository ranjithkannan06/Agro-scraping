"""
Profile Repository (collection: profiles, replacing farmers).

Security guarantees:
- Inherits strict ownership scoping from OwnedRepository.
- Encrypts plaintext phone into phone_enc (AES-256-GCM, versioned) and stores phone_bidx
  (HMAC-SHA256) on every write. Plaintext phone is NEVER written to MongoDB.
- Supports creating minimal consent-backed profiles at signup (phone/district added later).
- Decrypts phone_enc strictly in memory on read; never returns phone_enc or phone_bidx.
"""
from typing import Any, Dict, List, Mapping, Optional, Union

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorCollection

from app.core.crypto import decrypt_field, encrypt_field, normalize_phone, phone_blind_index
from app.core.masking import mask_phone
from app.repositories.base import OwnedRepository
from app.schemas.profile import (
    PROFILE_DB_READ_PROJECTION,
    PROFILE_NAME_PROJECTION,
    PROFILE_PUBLIC_PROJECTION,
    MinimalProfileCreate,
    ProfileCreate,
    ProfilePrivateResponse,
    ProfilePublicResponse,
    ProfileUpdate,
)


def _to_private_response(
    doc: Dict[str, Any],
    *,
    key: Optional[bytes] = None,
    keys: Optional[Mapping[str, bytes]] = None,
) -> ProfilePrivateResponse:
    phone_plain: Optional[str] = None
    phone_masked: Optional[str] = None
    if doc.get("phone_enc"):
        phone_plain = decrypt_field(doc["phone_enc"], key=key, keys=keys)
        phone_masked = mask_phone(phone_plain) or "***"

    return ProfilePrivateResponse(
        id=doc["id"],
        owner_id=doc["owner_id"],
        full_name=doc["full_name"],
        phone=phone_plain,
        phone_masked=phone_masked,
        village=doc.get("village"),
        district=doc.get("district"),
        state=doc["state"],
        land_acres=doc.get("land_acres"),
        preferred_language=doc["preferred_language"],
        consent_accepted=doc.get("consent_accepted", True),
        consent_version=doc["consent_version"],
        consent_at=doc["consent_at"],
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


def _to_public_response(
    doc: Dict[str, Any],
    *,
    key: Optional[bytes] = None,
    keys: Optional[Mapping[str, bytes]] = None,
) -> ProfilePublicResponse:
    phone_masked: Optional[str] = None
    if doc.get("phone_enc"):
        phone_plain = decrypt_field(doc["phone_enc"], key=key, keys=keys)
        phone_masked = mask_phone(phone_plain)
    return ProfilePublicResponse(
        id=doc["id"],
        owner_id=doc["owner_id"],
        full_name=doc["full_name"],
        phone_masked=phone_masked,
        village=doc.get("village"),
        district=doc.get("district"),
        state=doc["state"],
        land_acres=doc.get("land_acres"),
        preferred_language=doc["preferred_language"],
        created_at=doc["created_at"],
    )


class ProfileRepository(OwnedRepository):
    """Ownership-enforced repository for encrypted user profiles."""

    _default_projection = PROFILE_DB_READ_PROJECTION

    def __init__(
        self,
        collection: AsyncIOMotorCollection,
        owner_id: Union[str, ObjectId],
        *,
        encryption_key: Optional[bytes] = None,
        encryption_keys: Optional[Mapping[str, bytes]] = None,
        blind_index_key: Optional[bytes] = None,
    ) -> None:
        super().__init__(collection, owner_id)
        self._enc_key = encryption_key
        self._enc_keys = encryption_keys
        self._bidx_key = blind_index_key

    def _encrypt_phone_fields(self, raw_phone: str) -> Dict[str, str]:
        normalized = normalize_phone(raw_phone)
        return {
            "phone_enc": encrypt_field(normalized, key=self._enc_key, keys=self._enc_keys),
            "phone_bidx": phone_blind_index(normalized, key=self._bidx_key),
        }

    async def create_minimal(self, data: MinimalProfileCreate) -> ProfilePrivateResponse:
        """Create a minimal consent-backed profile at user signup."""
        if not isinstance(data, MinimalProfileCreate):
            data = MinimalProfileCreate.model_validate(data)
        payload = {
            "full_name": data.full_name,
            "phone_enc": None,
            "phone_bidx": None,
            "village": None,
            "district": None,
            "state": "Tamil Nadu",
            "land_acres": None,
            "preferred_language": data.preferred_language.value,
            "consent_accepted": data.consent_accepted,
            "consent_version": data.consent_version,
            "consent_at": data.consent_at,
        }
        doc = await self.insert_one(payload, projection=PROFILE_DB_READ_PROJECTION)
        return _to_private_response(doc, key=self._enc_key, keys=self._enc_keys)

    async def create(self, data: ProfileCreate) -> ProfilePrivateResponse:
        if not isinstance(data, ProfileCreate):
            data = ProfileCreate.model_validate(data)
        payload = data.model_dump(exclude={"phone"})
        payload["consent_accepted"] = True
        payload.update(self._encrypt_phone_fields(data.phone))
        doc = await self.insert_one(payload, projection=PROFILE_DB_READ_PROJECTION)
        return _to_private_response(doc, key=self._enc_key, keys=self._enc_keys)

    async def get_my_profile(self) -> Optional[ProfilePrivateResponse]:
        doc = await self.find_one(projection=PROFILE_DB_READ_PROJECTION)
        return _to_private_response(doc, key=self._enc_key, keys=self._enc_keys) if doc else None

    async def get_display_name(self) -> Optional[str]:
        doc = await self.find_one(projection=PROFILE_NAME_PROJECTION)
        return doc.get("full_name") if doc else None

    async def get_by_id(self, profile_id: Union[str, ObjectId]) -> Optional[ProfilePrivateResponse]:
        doc = await self.find_one(profile_id, projection=PROFILE_DB_READ_PROJECTION)
        return _to_private_response(doc, key=self._enc_key, keys=self._enc_keys) if doc else None

    async def get_public_by_id(
        self,
        profile_id: Union[str, ObjectId],
        *,
        include_masked_phone: bool = False,
    ) -> Optional[ProfilePublicResponse]:
        projection = PROFILE_DB_READ_PROJECTION if include_masked_phone else PROFILE_PUBLIC_PROJECTION
        doc = await self.find_one(profile_id, projection=projection)
        return _to_public_response(doc, key=self._enc_key, keys=self._enc_keys) if doc else None

    async def list_profiles(self, *, limit: int = 100, skip: int = 0) -> List[ProfilePrivateResponse]:
        docs = await self.find_many(projection=PROFILE_DB_READ_PROJECTION, limit=limit, skip=skip)
        return [_to_private_response(d, key=self._enc_key, keys=self._enc_keys) for d in docs]

    async def update(
        self,
        profile_id: Union[str, ObjectId],
        data: ProfileUpdate,
    ) -> Optional[ProfilePrivateResponse]:
        if not isinstance(data, ProfileUpdate):
            data = ProfileUpdate.model_validate(data)
        raw_updates = data.model_dump(exclude_unset=True)
        if not raw_updates:
            return await self.get_by_id(profile_id)
        if "phone" in raw_updates:
            phone_val = raw_updates.pop("phone")
            if phone_val is None:
                raise ValueError("phone cannot be set to null.")
            raw_updates.update(self._encrypt_phone_fields(phone_val))
        for non_nullable in ("full_name", "district", "state", "preferred_language", "consent_version", "consent_at"):
            if non_nullable in raw_updates and raw_updates[non_nullable] is None:
                raise ValueError(f"{non_nullable} cannot be set to null.")
        doc = await self.update_one(profile_id, raw_updates, projection=PROFILE_DB_READ_PROJECTION)
        return _to_private_response(doc, key=self._enc_key, keys=self._enc_keys) if doc else None

    async def delete(self, profile_id: Union[str, ObjectId]) -> bool:
        return await self.soft_delete_one(profile_id)
