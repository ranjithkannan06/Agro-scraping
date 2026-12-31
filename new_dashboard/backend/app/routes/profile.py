"""Authenticated profile, consent, export and reversible deletion requests."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from app.auth.dependencies import AuthenticatedPrincipal, require_role
from app.config.settings import settings
from app.database.deps import get_profile_repo_factory, get_sales_repo_factory, get_user_repo
from app.schemas import UserRole
from app.schemas.common import StrictBaseModel, utc_now
from app.schemas.profile import ProfileUpdate

router = APIRouter(tags=["Profile"])
current = Depends(require_role(UserRole.CUSTOMER, UserRole.ADMIN, UserRole.SUPER_ADMIN))


class Consent(StrictBaseModel):
    consent_accepted: Literal[True]
    consent_version: str = Field(min_length=1, max_length=32)


async def _profile(repo):
    profile = await repo.get_my_profile()
    if not profile:
        raise HTTPException(404, "Profile not found.")
    return profile


def _consent(profile):
    current_version = settings.CURRENT_CONSENT_VERSION
    return dict(consent_accepted=profile.consent_accepted, consent_version=profile.consent_version,
                consent_at=profile.consent_at, current_required_version=current_version,
                needs_reconsent=not profile.consent_accepted or profile.consent_version != current_version)


@router.get("/me/profile")
async def get_my_profile(principal: AuthenticatedPrincipal = current,
                         profiles=Depends(get_profile_repo_factory), users=Depends(get_user_repo)):
    profile = await _profile(profiles(principal.user.id))
    return {**profile.model_dump(mode="json"), "deletion_scheduled_for": await users.deletion_date(principal.user.id)}


@router.put("/me/profile")
async def update_my_profile(data: ProfileUpdate, principal: AuthenticatedPrincipal = current,
                            profiles=Depends(get_profile_repo_factory), users=Depends(get_user_repo)):
    if {"consent_at", "consent_version"} & data.model_fields_set:
        raise HTTPException(422, "Use the consent endpoint.")
    repo = profiles(principal.user.id)
    profile = await _profile(repo)
    try:
        updated = await repo.update(profile.id, data)
    except ValueError as exc:
        raise HTTPException(422, "Invalid profile fields.") from exc
    if not updated:
        raise HTTPException(404, "Profile not found.")
    return {**updated.model_dump(mode="json"), "deletion_scheduled_for": await users.deletion_date(principal.user.id)}


@router.get("/me/consent")
async def get_my_consent(principal: AuthenticatedPrincipal = current, profiles=Depends(get_profile_repo_factory)):
    return _consent(await _profile(profiles(principal.user.id)))


@router.post("/me/consent")
async def update_my_consent(data: Consent, principal: AuthenticatedPrincipal = current,
                            profiles=Depends(get_profile_repo_factory)):
    if data.consent_version != settings.CURRENT_CONSENT_VERSION:
        raise HTTPException(422, "Accept the current consent version.")
    repo = profiles(principal.user.id)
    profile = await _profile(repo)
    await repo.update_one(profile.id, {**data.model_dump(), "consent_at": utc_now()})
    return _consent(await _profile(repo))


@router.get("/me/export")
async def export_my_data(principal: AuthenticatedPrincipal = current,
                         profiles=Depends(get_profile_repo_factory), sales=Depends(get_sales_repo_factory)):
    user = principal.user
    profile = await profiles(user.id).get_my_profile()
    return dict(exported_at=utc_now(), user=user.model_dump(include={
        "id", "email", "role", "is_active", "email_verified", "created_at"
    }, mode="json"), profile=profile, sales=await sales(user.id).export_sales())


@router.delete("/me", status_code=202)
async def request_account_deletion(principal: AuthenticatedPrincipal = current, users=Depends(get_user_repo)):
    days = settings.DELETION_GRACE_DAYS
    due = await users.schedule_deletion(principal.user.id, days)
    return dict(status="scheduled", scheduled_for=due, grace_days=days)


@router.post("/me/cancel-deletion")
async def cancel_account_deletion(principal: AuthenticatedPrincipal = current, users=Depends(get_user_repo)):
    if not await users.cancel_deletion(principal.user.id):
        raise HTTPException(409, "No pending deletion within the grace period.")
    return dict(status="cancelled", scheduled_for=None, grace_days=settings.DELETION_GRACE_DAYS)
