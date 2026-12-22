"""
Authentication Routes (/auth/*).

Implements:
- POST /auth/signup (customer signup, consent record, verification email, enumeration-safe response)
- POST /auth/verify-email (24h single-use hashed token, conditional one-time super_admin bootstrap)
- POST /auth/login (dummy Argon2 timing guard, 5-attempt/15m lockout, web cookies vs mobile JSON)
- POST /auth/refresh (refresh rotation + reuse family revocation + audit log)
- POST /auth/logout (revoke current family, clear cookies)
- POST /auth/logout-all (revoke all user refresh sessions, clear cookies)
- GET  /auth/me (safe authenticated user profile summary)
- POST /auth/forgot-password (enumeration-safe, 1h single-use hashed token)
- POST /auth/reset-password (password policy, password update + token_version bump + revoke sessions)
- POST /auth/change-password (requires current password, same revocation behavior)
"""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status

from app.auth.dependencies import (
    ACCESS_COOKIE_NAME,
    AuthenticatedPrincipal,
    CSRF_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    RequestContext,
    allow_public,
    get_email_backend,
    get_request_context,
    require_role,
)
from app.auth.email import EmailBackend
from app.auth.security import (
    PasswordPolicyError,
    create_access_token,
    create_csrf_token,
    generate_family_id,
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    needs_rehash,
    run_dummy_password_verify,
    validate_password_policy,
    verify_password,
)
from app.config.settings import settings
from app.core.masking import mask_email
from app.database.deps import (
    get_audit_repo,
    get_password_reset_token_repo,
    get_profile_repo_factory,
    get_refresh_token_repo,
    get_user_repo,
    get_verification_token_repo,
)
from app.repositories import (
    AuditRepository,
    DuplicateEmailError,
    PasswordResetTokenRepository,
    RefreshTokenRepository,
    UserRepository,
    VerificationTokenRepository,
)
from app.schemas import (
    AuditLogCreate,
    AuthMeResponse,
    AuthMessageResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    MinimalProfileCreate,
    PasswordTokenPurpose,
    RefreshRequest,
    RefreshTokenCreate,
    ResetPasswordRequest,
    SignupRequest,
    TokenBundleResponse,
    UserCreate,
    UserRole,
    VerifyEmailRequest,
    utc_now,
)

router = APIRouter()

_GENERIC_SIGNUP_MSG = "If your account can be registered, please check your email for next steps."
_GENERIC_LOGIN_ERROR = "Invalid email or password."
_GENERIC_FORGOT_MSG = "If an account with that email exists, password reset instructions have been sent."


def _set_auth_cookies(response: Response, *, access_token: str, refresh_token: str, csrf_token: str) -> None:
    common = {
        "secure": settings.COOKIE_SECURE,
        "samesite": "lax",
        "domain": settings.COOKIE_DOMAIN,
    }
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        path="/",
        max_age=settings.ACCESS_TOKEN_MINUTES * 60,
        **common,
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        path="/auth/refresh",
        max_age=settings.REFRESH_TOKEN_DAYS * 86400,
        **common,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        path="/",
        max_age=settings.REFRESH_TOKEN_DAYS * 86400,
        **common,
    )


def _clear_auth_cookies(response: Response) -> None:
    common = {
        "secure": settings.COOKIE_SECURE,
        "samesite": "lax",
        "domain": settings.COOKIE_DOMAIN,
    }
    response.delete_cookie(key=ACCESS_COOKIE_NAME, path="/", **common)
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/auth/refresh", **common)
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/", **common)


async def _write_audit(
    audit_repo: AuditRepository,
    ctx: RequestContext,
    *,
    actor_id: str,
    actor_role: str,
    action: str,
    target_type: str,
    target_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> None:
    await audit_repo.append(
        AuditLogCreate(
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            target_type=target_type,
            target_id=target_id,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            metadata=metadata or {},
        )
    )


@router.post("/signup", response_model=AuthMessageResponse, dependencies=[Depends(allow_public)])
async def signup(
    payload: SignupRequest,
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    profile_repo_factory=Depends(get_profile_repo_factory),
    verif_repo: VerificationTokenRepository = Depends(get_verification_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
    email_backend: EmailBackend = Depends(get_email_backend),
):
    try:
        validate_password_policy(payload.password, payload.email)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Always compute Argon2id hash upfront so timing is similar whether email exists or not
    pw_hash = hash_password(payload.password)
    masked = mask_email(payload.email) or "***"

    existing = await user_repo.find_auth_by_email(payload.email)
    if existing is not None:
        display_name = await profile_repo_factory(existing.id).get_display_name() or "there"
        await email_backend.send_already_registered_email(to_email=existing.email, full_name=display_name)
        await _write_audit(
            audit_repo,
            ctx,
            actor_id=existing.id or "anonymous",
            actor_role=existing.role.value,
            action="SIGNUP_DUPLICATE_EMAIL",
            target_type="user",
            target_id=existing.id,
            metadata={"email_masked": masked},
        )
        return AuthMessageResponse(message=_GENERIC_SIGNUP_MSG)

    try:
        created_user = await user_repo.create(
            UserCreate(
                email=payload.email,
                password_hash=pw_hash,
                role=UserRole.CUSTOMER,
            )
        )
    except DuplicateEmailError:
        await _write_audit(
            audit_repo,
            ctx,
            actor_id="anonymous",
            actor_role="anonymous",
            action="SIGNUP_DUPLICATE_EMAIL",
            target_type="user",
            metadata={"email_masked": masked},
        )
        return AuthMessageResponse(message=_GENERIC_SIGNUP_MSG)

    await profile_repo_factory(created_user.id).create_minimal(
        MinimalProfileCreate(
            full_name=payload.full_name,
            consent_accepted=payload.consent_accepted,
            consent_version=payload.consent_version,
        )
    )

    raw_token, token_hash = generate_opaque_token(32)
    await verif_repo.issue_token(user_id=created_user.id, token_hash=token_hash, ttl_hours=24)
    verify_url = f"{settings.FRONTEND_URL}/verify-email?token={raw_token}"
    await email_backend.send_verification_email(
        to_email=created_user.email,
        full_name=payload.full_name,
        verify_url=verify_url,
    )
    await _write_audit(
        audit_repo,
        ctx,
        actor_id=created_user.id,
        actor_role=UserRole.CUSTOMER.value,
        action="SIGNUP",
        target_type="user",
        target_id=created_user.id,
        metadata={"email_masked": masked, "consent_version": payload.consent_version},
    )
    return AuthMessageResponse(message=_GENERIC_SIGNUP_MSG)


@router.post("/verify-email", response_model=AuthMessageResponse, dependencies=[Depends(allow_public)])
async def verify_email(
    payload: VerifyEmailRequest,
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    verif_repo: VerificationTokenRepository = Depends(get_verification_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    token_hash = hash_opaque_token(payload.token)
    consumed = await verif_repo.consume_token(token_hash)
    if consumed is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )

    user = await user_repo.find_auth_by_id(consumed.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )

    verified_user = await user_repo.mark_email_verified(user.id)
    if verified_user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )

    masked = mask_email(verified_user.email) or "***"
    await _write_audit(
        audit_repo,
        ctx,
        actor_id=verified_user.id,
        actor_role=verified_user.role.value,
        action="EMAIL_VERIFIED",
        target_type="user",
        target_id=verified_user.id,
        metadata={"email_masked": masked},
    )

    # Conditional one-time super_admin bootstrap ONLY after email verification
    if verified_user.email == settings.SUPER_ADMIN_EMAIL and verified_user.role != UserRole.SUPER_ADMIN:
        promoted, updated_user = await user_repo.promote_to_super_admin_atomic(verified_user.id)
        if promoted and updated_user is not None:
            await _write_audit(
                audit_repo,
                ctx,
                actor_id=updated_user.id,
                actor_role=UserRole.SUPER_ADMIN.value,
                action="SUPER_ADMIN_BOOTSTRAPPED",
                target_type="user",
                target_id=updated_user.id,
                metadata={"email_masked": masked, "old_role": verified_user.role.value, "new_role": "super_admin"},
            )
        else:
            await _write_audit(
                audit_repo,
                ctx,
                actor_id=verified_user.id,
                actor_role=verified_user.role.value,
                action="SUPER_ADMIN_BOOTSTRAP_IGNORED",
                target_type="user",
                target_id=verified_user.id,
                metadata={"email_masked": masked, "reason": "super_admin_already_exists"},
            )

    return AuthMessageResponse(message="Email verified successfully.")


@router.post("/login", response_model=AuthMeResponse | TokenBundleResponse, dependencies=[Depends(allow_public)])
async def login(
    payload: LoginRequest,
    response: Response,
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    profile_repo_factory=Depends(get_profile_repo_factory),
    refresh_repo: RefreshTokenRepository = Depends(get_refresh_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    now = utc_now()
    masked = mask_email(payload.email) or "***"
    user = await user_repo.find_auth_by_email(payload.email)

    # Unknown user or pending invite (no password_hash) -> run dummy Argon2 verify for timing parity
    if user is None or not user.password_hash:
        run_dummy_password_verify(payload.password)
        await _write_audit(
            audit_repo,
            ctx,
            actor_id=user.id if user else "anonymous",
            actor_role=user.role.value if user else "anonymous",
            action="LOGIN_FAILED",
            target_type="user",
            target_id=user.id if user else None,
            metadata={"email_masked": masked, "reason": "invalid_credentials"},
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_GENERIC_LOGIN_ERROR)

    # Enforce active lockout window (still run dummy verify to avoid timing leak)
    if user.locked_until is not None and user.locked_until > now:
        run_dummy_password_verify(payload.password)
        await _write_audit(
            audit_repo,
            ctx,
            actor_id=user.id,
            actor_role=user.role.value,
            action="LOGIN_LOCKED_ATTEMPT",
            target_type="user",
            target_id=user.id,
            metadata={"email_masked": masked},
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_GENERIC_LOGIN_ERROR)

    # Verify password hash
    if not verify_password(payload.password, user.password_hash):
        fail_count, locked_until = await user_repo.record_failed_login(
            user.id,
            max_attempts=5,
            lockout_minutes=15,
        )
        await _write_audit(
            audit_repo,
            ctx,
            actor_id=user.id,
            actor_role=user.role.value,
            action="LOGIN_FAILED",
            target_type="user",
            target_id=user.id,
            metadata={"email_masked": masked, "failed_login_count": fail_count},
        )
        if locked_until is not None and fail_count >= 5:
            await _write_audit(
                audit_repo,
                ctx,
                actor_id=user.id,
                actor_role=user.role.value,
                action="ACCOUNT_LOCKED",
                target_type="user",
                target_id=user.id,
                metadata={"email_masked": masked, "lockout_minutes": 15},
            )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_GENERIC_LOGIN_ERROR)

    # Reject inactive, soft-deleted, or unverified accounts with identical generic error
    if not user.is_active or user.deleted_at is not None or not user.email_verified:
        await _write_audit(
            audit_repo,
            ctx,
            actor_id=user.id,
            actor_role=user.role.value,
            action="LOGIN_BLOCKED",
            target_type="user",
            target_id=user.id,
            metadata={
                "email_masked": masked,
                "reason": "unverified" if not user.email_verified else "inactive",
            },
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_GENERIC_LOGIN_ERROR)

    # Reset lockout counters and transparently rehash if Argon2 parameters upgraded
    rehashed = hash_password(payload.password) if needs_rehash(user.password_hash) else None
    await user_repo.reset_login_failures(user.id, rehashed_password=rehashed)

    family_id = generate_family_id()
    raw_refresh, refresh_hash = generate_opaque_token(32)
    refresh_expires = now + timedelta(days=settings.REFRESH_TOKEN_DAYS)
    await refresh_repo.create_token(
        RefreshTokenCreate(
            user_id=user.id,
            token_hash=refresh_hash,
            family_id=family_id,
            expires_at=refresh_expires,
            user_agent=ctx.user_agent,
        )
    )

    access_token = create_access_token(
        user.id,
        user.token_version,
        family_id=family_id,
    )
    display_name = await profile_repo_factory(user.id).get_display_name()
    me = AuthMeResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        name=display_name,
    )

    await _write_audit(
        audit_repo,
        ctx,
        actor_id=user.id,
        actor_role=user.role.value,
        action="LOGIN_SUCCESS",
        target_type="user",
        target_id=user.id,
        metadata={"email_masked": masked, "client": "mobile" if ctx.is_mobile else "web"},
    )

    if ctx.is_mobile:
        return TokenBundleResponse(
            access_token=access_token,
            refresh_token=raw_refresh,
            token_type="Bearer",
            expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
            user=me,
        )

    csrf_token = create_csrf_token()
    _set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=raw_refresh,
        csrf_token=csrf_token,
    )
    return me


@router.post("/refresh", response_model=AuthMeResponse | TokenBundleResponse, dependencies=[Depends(allow_public)])
async def refresh_session(
    request: Request,
    response: Response,
    payload: Optional[RefreshRequest] = Body(default=None),
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    profile_repo_factory=Depends(get_profile_repo_factory),
    refresh_repo: RefreshTokenRepository = Depends(get_refresh_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    cookie_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    body_refresh = payload.refresh_token if payload else None
    raw_refresh = cookie_refresh or (body_refresh if ctx.is_mobile else None)
    if not raw_refresh or not raw_refresh.strip():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")

    old_hash = hash_opaque_token(raw_refresh.strip())
    new_raw_refresh, new_refresh_hash = generate_opaque_token(32)
    new_expires = utc_now() + timedelta(days=settings.REFRESH_TOKEN_DAYS)

    outcome, token_doc = await refresh_repo.rotate_token(
        old_token_hash=old_hash,
        new_token_hash=new_refresh_hash,
        expires_at=new_expires,
        user_agent=ctx.user_agent,
    )

    if outcome == "reuse_detected" and token_doc is not None:
        await _write_audit(
            audit_repo,
            ctx,
            actor_id=token_doc.user_id,
            actor_role="unknown",
            action="REFRESH_REUSE_DETECTED",
            target_type="refresh_token",
            target_id=token_doc.id,
            metadata={"family_id": token_doc.family_id},
        )
        if not ctx.is_mobile:
            _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session revoked due to token reuse.")

    if outcome != "rotated" or token_doc is None:
        if not ctx.is_mobile:
            _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token.")

    user = await user_repo.find_auth_by_id(token_doc.user_id)
    if user is None or not user.is_active or user.deleted_at is not None or not user.email_verified:
        await refresh_repo.revoke_family(token_doc.family_id)
        if not ctx.is_mobile:
            _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token.")

    access_token = create_access_token(
        user.id,
        user.token_version,
        family_id=token_doc.family_id,
    )
    display_name = await profile_repo_factory(user.id).get_display_name()
    me = AuthMeResponse(id=user.id, email=user.email, role=user.role, name=display_name)

    if ctx.is_mobile:
        return TokenBundleResponse(
            access_token=access_token,
            refresh_token=new_raw_refresh,
            token_type="Bearer",
            expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
            user=me,
        )

    csrf_token = create_csrf_token()
    _set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=new_raw_refresh,
        csrf_token=csrf_token,
    )
    return me


@router.post("/logout", response_model=AuthMessageResponse)
async def logout(
    response: Response,
    payload: Optional[LogoutRequest] = Body(default=None),
    principal: AuthenticatedPrincipal = Depends(
        require_role(UserRole.CUSTOMER, UserRole.ADMIN, UserRole.SUPER_ADMIN)
    ),
    ctx: RequestContext = Depends(get_request_context),
    refresh_repo: RefreshTokenRepository = Depends(get_refresh_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    family_to_revoke = principal.claims.fam
    if family_to_revoke is None and payload and payload.refresh_token:
        doc = await refresh_repo.find_by_hash(hash_opaque_token(payload.refresh_token.strip()))
        if doc is not None and doc.user_id == principal.user.id:
            family_to_revoke = doc.family_id

    if family_to_revoke:
        await refresh_repo.revoke_family(family_to_revoke)

    _clear_auth_cookies(response)
    await _write_audit(
        audit_repo,
        ctx,
        actor_id=principal.user.id,
        actor_role=principal.user.role.value,
        action="LOGOUT",
        target_type="user",
        target_id=principal.user.id,
        metadata={"email_masked": mask_email(principal.user.email) or "***"},
    )
    return AuthMessageResponse(message="Logged out successfully.")


@router.post("/logout-all", response_model=AuthMessageResponse)
async def logout_all(
    response: Response,
    principal: AuthenticatedPrincipal = Depends(
        require_role(UserRole.CUSTOMER, UserRole.ADMIN, UserRole.SUPER_ADMIN)
    ),
    ctx: RequestContext = Depends(get_request_context),
    refresh_repo: RefreshTokenRepository = Depends(get_refresh_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    revoked_count = await refresh_repo.revoke_user_sessions(principal.user.id)
    _clear_auth_cookies(response)
    await _write_audit(
        audit_repo,
        ctx,
        actor_id=principal.user.id,
        actor_role=principal.user.role.value,
        action="LOGOUT_ALL",
        target_type="user",
        target_id=principal.user.id,
        metadata={"revoked_count": revoked_count, "email_masked": mask_email(principal.user.email) or "***"},
    )
    return AuthMessageResponse(message="All sessions have been revoked.")


@router.get("/me", response_model=AuthMeResponse)
async def get_me(
    principal: AuthenticatedPrincipal = Depends(
        require_role(UserRole.CUSTOMER, UserRole.ADMIN, UserRole.SUPER_ADMIN)
    ),
    profile_repo_factory=Depends(get_profile_repo_factory),
):
    display_name = await profile_repo_factory(principal.user.id).get_display_name()
    return AuthMeResponse(
        id=principal.user.id,
        email=principal.user.email,
        role=principal.user.role,
        name=display_name,
    )


@router.post("/forgot-password", response_model=AuthMessageResponse, dependencies=[Depends(allow_public)])
async def forgot_password(
    payload: ForgotPasswordRequest,
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    profile_repo_factory=Depends(get_profile_repo_factory),
    reset_repo: PasswordResetTokenRepository = Depends(get_password_reset_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
    email_backend: EmailBackend = Depends(get_email_backend),
):
    user = await user_repo.find_auth_by_email(payload.email)
    if user is not None and user.is_active and user.deleted_at is None:
        raw_token, token_hash = generate_opaque_token(32)
        await reset_repo.issue_token(
            user_id=user.id,
            token_hash=token_hash,
            purpose=PasswordTokenPurpose.PASSWORD_RESET,
            ttl_hours=1,
        )
        display_name = await profile_repo_factory(user.id).get_display_name() or "there"
        reset_url = f"{settings.FRONTEND_URL}/reset-password?token={raw_token}"
        await email_backend.send_password_reset_email(
            to_email=user.email,
            full_name=display_name,
            reset_url=reset_url,
        )
        await _write_audit(
            audit_repo,
            ctx,
            actor_id=user.id,
            actor_role=user.role.value,
            action="PASSWORD_RESET_REQUESTED",
            target_type="user",
            target_id=user.id,
            metadata={"email_masked": mask_email(user.email) or "***"},
        )

    return AuthMessageResponse(message=_GENERIC_FORGOT_MSG)


@router.post("/reset-password", response_model=AuthMessageResponse, dependencies=[Depends(allow_public)])
async def reset_password(
    payload: ResetPasswordRequest,
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    reset_repo: PasswordResetTokenRepository = Depends(get_password_reset_token_repo),
    refresh_repo: RefreshTokenRepository = Depends(get_refresh_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    # Pre-validate basic password strength before consuming single-use token
    try:
        validate_password_policy(payload.new_password)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    token_hash = hash_opaque_token(payload.token)
    consumed = await reset_repo.consume_token(
        token_hash,
        allowed_purposes=(PasswordTokenPurpose.PASSWORD_RESET, PasswordTokenPurpose.ADMIN_INVITE),
    )
    if consumed is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user = await user_repo.find_auth_by_id(consumed.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    try:
        validate_password_policy(payload.new_password, user.email)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    new_hash = hash_password(payload.new_password)
    is_invite = consumed.purpose == PasswordTokenPurpose.ADMIN_INVITE
    updated = await user_repo.update_password_and_bump_version(
        user.id,
        new_hash,
        verify_email=is_invite,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to reset password.",
        )

    await refresh_repo.revoke_user_sessions(user.id)
    await _write_audit(
        audit_repo,
        ctx,
        actor_id=user.id,
        actor_role=updated.role.value,
        action="ADMIN_INVITE_ACCEPTED" if is_invite else "PASSWORD_RESET",
        target_type="user",
        target_id=user.id,
        metadata={"email_masked": mask_email(user.email) or "***"},
    )
    return AuthMessageResponse(message="Password has been reset successfully.")


@router.post("/change-password", response_model=AuthMessageResponse)
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(
        require_role(UserRole.CUSTOMER, UserRole.ADMIN, UserRole.SUPER_ADMIN)
    ),
    ctx: RequestContext = Depends(get_request_context),
    user_repo: UserRepository = Depends(get_user_repo),
    refresh_repo: RefreshTokenRepository = Depends(get_refresh_token_repo),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    if not verify_password(payload.current_password, principal.user.password_hash):
        await _write_audit(
            audit_repo,
            ctx,
            actor_id=principal.user.id,
            actor_role=principal.user.role.value,
            action="PASSWORD_CHANGE_FAILED",
            target_type="user",
            target_id=principal.user.id,
            metadata={"email_masked": mask_email(principal.user.email) or "***"},
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")

    try:
        validate_password_policy(payload.new_password, principal.user.email)
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=422,
            detail="New password must differ from current password.",
        )

    new_hash = hash_password(payload.new_password)
    await user_repo.update_password_and_bump_version(principal.user.id, new_hash)
    await refresh_repo.revoke_user_sessions(principal.user.id)
    if principal.auth_method == "cookie":
        _clear_auth_cookies(response)

    await _write_audit(
        audit_repo,
        ctx,
        actor_id=principal.user.id,
        actor_role=principal.user.role.value,
        action="PASSWORD_CHANGED",
        target_type="user",
        target_id=principal.user.id,
        metadata={"email_masked": mask_email(principal.user.email) or "***"},
    )
    return AuthMessageResponse(message="Password changed successfully.")
