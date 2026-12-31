"""Masked admin details and audited, quota-limited phone access."""
from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import Field, ValidationError

from app.auth.dependencies import AuthenticatedPrincipal, require_role
from app.config.settings import settings
from app.database.deps import get_admin_user_repo, get_profile_repo_factory, get_user_repo, get_audit_repo
from app.schemas import AuditLogCreate, UserRole
from app.schemas.common import StrictBaseModel

router = APIRouter(tags=["Admin Users"])
admin = Depends(require_role(UserRole.ADMIN, UserRole.SUPER_ADMIN))
object_id = Path(pattern=r"^[0-9a-fA-F]{24}$")


class RevealReason(StrictBaseModel):
    reason: str = Field(min_length=5, max_length=200)


@router.get("/users/{user_id}")
async def get_admin_user_detail(user_id: str = object_id, principal: AuthenticatedPrincipal = admin,
                                admins=Depends(get_admin_user_repo), profiles=Depends(get_profile_repo_factory)):
    user = await admins.get_user(user_id)
    if not user:
        raise HTTPException(404, "User not found.")
    profile = await profiles(user_id).get_my_profile()
    result = user.model_dump()
    if profile:
        result.update(profile.model_dump(include={"full_name", "district", "state", "preferred_language"}))
    return result


@router.post("/users/{user_id}/reveal-phone")
async def reveal_user_phone(data: RevealReason, user_id: str = object_id,
                            principal: AuthenticatedPrincipal = admin, admins=Depends(get_admin_user_repo),
                            profiles=Depends(get_profile_repo_factory), users=Depends(get_user_repo),
                            audit=Depends(get_audit_repo)):
    actor = str(principal.user.id)
    try:
        event = AuditLogCreate(actor_id=actor, actor_role=principal.user.role.value,
                               action="reveal_phone", target_type="user", target_id=user_id,
                               metadata={"reason": data.reason})
    except ValidationError as exc:
        raise HTTPException(422, "Reason must not include personal details.") from exc
    user = await admins.get_user(user_id)
    if not user or not user.phone_masked:
        raise HTTPException(404, "Phone unavailable.")
    remaining = await users.claim_reveal(actor, settings.REVEAL_PHONE_DAILY_LIMIT)
    if remaining is None:
        raise HTTPException(429, "Daily reveal limit reached.")
    await audit.append(event)
    profile = await profiles(user_id).get_my_profile()
    if not profile or not profile.phone:
        raise HTTPException(404, "Phone unavailable.")
    return dict(user_id=user_id, phone=profile.phone, remaining_daily_reveals=remaining)
