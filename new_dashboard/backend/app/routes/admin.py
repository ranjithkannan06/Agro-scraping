"""
Admin & Super Admin Management Routes (/admin/*).

RBAC policy:
- POST /admin/admins: super_admin only (promotes verified customer or invites new admin with 48h link)
- DELETE /admin/admins/{user_id}: super_admin only (demotes admin -> customer, bumps token_version, revokes sessions; self-demotion forbidden)
- GET /admin/users: admin and super_admin (returns masked AdminUserView records only)
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.dependencies import (
    AuthenticatedPrincipal,
    RequestContext,
    get_email_backend,
    get_request_context,
    require_role,
)
from app.auth.email import EmailBackend
from app.auth.security import generate_opaque_token
from app.config.settings import settings
from app.core.masking import mask_email
from app.database.deps import (
    get_admin_user_repo,
    get_audit_repo,
    get_password_reset_token_repo,
    get_refresh_token_repo,
    get_user_repo,
)
from app.repositories import (
    AdminUserRepository,
    AuditRepository,
    PasswordResetTokenRepository,
    RefreshTokenRepository,
    UserRepository,
)
from app.schemas import (
    AdminActionResponse,
    AdminInviteRequest,
    AdminUserView,
    AuditLogCreate,
    PasswordTokenPurpose,
    UserRole,
)

router = APIRouter()


@router.post("/admins", response_model=AdminActionResponse)
async def create_or_promote_admin(
    payload: AdminInviteRequest,
    principal: AuthenticatedPrincipal = Depends(require_role(UserRole.SUPER_ADMIN)),
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    reset_repo: PasswordResetTokenRepository = Depends(get_password_reset_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
    email_backend: EmailBackend = Depends(get_email_backend),
):
    masked = mask_email(payload.email) or "***"
    existing = await user_repo.find_auth_by_email(payload.email)

    if existing is not None:
        if existing.role == UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot modify super_admin role.")

        if existing.role == UserRole.ADMIN:
            if existing.password_hash is None:
                # Pending invited admin: reissue 48h invite link
                raw_token, token_hash = generate_opaque_token(32)
                await reset_repo.issue_token(
                    user_id=existing.id,
                    token_hash=token_hash,
                    purpose=PasswordTokenPurpose.ADMIN_INVITE,
                    ttl_hours=48,
                )
                invite_url = f"{settings.FRONTEND_URL}/reset-password?token={raw_token}"
                await email_backend.send_admin_invite_email(to_email=existing.email, invite_url=invite_url)
                await audit_repo.append(
                    AuditLogCreate(
                        actor_id=principal.user.id,
                        actor_role=principal.user.role.value,
                        action="ADMIN_CREATED",
                        target_type="user",
                        target_id=existing.id,
                        ip=ctx.ip,
                        user_agent=ctx.user_agent,
                        metadata={"email_masked": masked, "mode": "invite_resent"},
                    )
                )
                return AdminActionResponse(
                    message="Admin invitation re-sent.",
                    user_id=existing.id,
                    role=UserRole.ADMIN,
                    status="invited",
                )
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User is already an admin.")

        if not existing.email_verified or not existing.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Existing customer account must be active and email-verified before promotion.",
            )

        promoted = await user_repo.update_role_and_bump_version(existing.id, UserRole.ADMIN)
        if promoted is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unable to promote user.")

        await audit_repo.append(
            AuditLogCreate(
                actor_id=principal.user.id,
                actor_role=principal.user.role.value,
                action="ROLE_CHANGED",
                target_type="user",
                target_id=promoted.id,
                ip=ctx.ip,
                user_agent=ctx.user_agent,
                metadata={
                    "email_masked": masked,
                    "old_role": UserRole.CUSTOMER.value,
                    "new_role": UserRole.ADMIN.value,
                },
            )
        )
        await audit_repo.append(
            AuditLogCreate(
                actor_id=principal.user.id,
                actor_role=principal.user.role.value,
                action="ADMIN_CREATED",
                target_type="user",
                target_id=promoted.id,
                ip=ctx.ip,
                user_agent=ctx.user_agent,
                metadata={
                    "email_masked": masked,
                    "old_role": UserRole.CUSTOMER.value,
                    "new_role": UserRole.ADMIN.value,
                    "mode": "promoted",
                },
            )
        )
        return AdminActionResponse(
            message="Verified customer promoted to admin.",
            user_id=promoted.id,
            role=UserRole.ADMIN,
            status="promoted",
        )

    # New invited admin account (must set password within 48h)
    invited = await user_repo.create_invited_admin(payload.email)
    raw_token, token_hash = generate_opaque_token(32)
    await reset_repo.issue_token(
        user_id=invited.id,
        token_hash=token_hash,
        purpose=PasswordTokenPurpose.ADMIN_INVITE,
        ttl_hours=48,
    )
    invite_url = f"{settings.FRONTEND_URL}/reset-password?token={raw_token}"
    await email_backend.send_admin_invite_email(to_email=invited.email, invite_url=invite_url)

    await audit_repo.append(
        AuditLogCreate(
            actor_id=principal.user.id,
            actor_role=principal.user.role.value,
            action="ADMIN_CREATED",
            target_type="user",
            target_id=invited.id,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            metadata={"email_masked": masked, "new_role": UserRole.ADMIN.value, "mode": "invited"},
        )
    )
    return AdminActionResponse(
        message="Admin invitation sent.",
        user_id=invited.id,
        role=UserRole.ADMIN,
        status="invited",
    )


@router.delete("/admins/{user_id}", response_model=AdminActionResponse)
async def demote_admin(
    user_id: str,
    principal: AuthenticatedPrincipal = Depends(require_role(UserRole.SUPER_ADMIN)),
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    refresh_repo: RefreshTokenRepository = Depends(get_refresh_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    if user_id == principal.user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Super admin cannot demote or delete themselves.",
        )

    try:
        target = await user_repo.find_auth_by_id(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin user not found.")
    if target.role == UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot demote super_admin.")
    if target.role != UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target user is not an admin.")

    demoted = await user_repo.update_role_and_bump_version(target.id, UserRole.CUSTOMER)
    if demoted is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unable to demote admin.")
    await refresh_repo.revoke_user_sessions(target.id)

    await audit_repo.append(
        AuditLogCreate(
            actor_id=principal.user.id,
            actor_role=principal.user.role.value,
            action="ROLE_CHANGED",
            target_type="user",
            target_id=demoted.id,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            metadata={
                "email_masked": mask_email(target.email) or "***",
                "old_role": UserRole.ADMIN.value,
                "new_role": UserRole.CUSTOMER.value,
            },
        )
    )
    await audit_repo.append(
        AuditLogCreate(
            actor_id=principal.user.id,
            actor_role=principal.user.role.value,
            action="ADMIN_REMOVED",
            target_type="user",
            target_id=demoted.id,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            metadata={
                "email_masked": mask_email(target.email) or "***",
                "old_role": UserRole.ADMIN.value,
                "new_role": UserRole.CUSTOMER.value,
            },
        )
    )
    return AdminActionResponse(
        message="Admin demoted to customer.",
        user_id=demoted.id,
        role=UserRole.CUSTOMER,
        status="demoted",
    )


@router.get("/users", response_model=List[AdminUserView])
async def list_users_masked(
    include_deleted: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=500),
    skip: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_role(UserRole.ADMIN, UserRole.SUPER_ADMIN)),
    admin_repo: AdminUserRepository = Depends(get_admin_user_repo),
):
    return await admin_repo.list_users(include_deleted=include_deleted, limit=limit, skip=skip)
