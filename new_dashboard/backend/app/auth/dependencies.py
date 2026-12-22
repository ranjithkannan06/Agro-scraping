"""
Authentication & RBAC Dependencies for FastAPI routes.

Security guarantees:
- get_current_user loads the user fresh from MongoDB on every request.
- Rejects inactive, soft-deleted, unverified users, and tokens whose 'ver'
  claim does not match user.token_version.
- Role authorization comes strictly from the database UserInDB.role (never JWT claims).
- Every route must explicitly declare either require_role(...) or allow_public so
  default-deny router verification catches any unprotected endpoint.
"""
from dataclasses import dataclass
from typing import Callable, FrozenSet, Literal, Optional

from fastapi import Depends, HTTPException, Request, status

from app.auth.email import EmailBackend, create_email_backend
from app.auth.security import AccessTokenClaims, TokenValidationError, decode_access_token
from app.database.deps import get_user_repo
from app.repositories import UserRepository
from app.schemas import UserInDB, UserRole

ACCESS_COOKIE_NAME = "hh_access_token"
REFRESH_COOKIE_NAME = "hh_refresh_token"
CSRF_COOKIE_NAME = "hh_csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
MAX_UA_LEN = 256


@dataclass(frozen=True)
class RequestContext:
    """Sanitized HTTP metadata for audit logs and client-type detection."""

    ip: Optional[str]
    user_agent: Optional[str]
    is_mobile: bool


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Authenticated user loaded fresh from DB alongside validated access token claims."""

    user: UserInDB
    claims: AccessTokenClaims
    auth_method: Literal["cookie", "bearer"]


async def allow_public() -> None:
    """Explicit security marker dependency for intentionally public endpoints."""
    return None


allow_public._is_public_route_marker = True  # type: ignore[attr-defined]


def get_email_backend() -> EmailBackend:
    """Injectable email backend provider."""
    return create_email_backend()


def get_request_context(request: Request) -> RequestContext:
    """Extract client IP, truncated User-Agent, and mobile client indicator."""
    ip = request.client.host if request.client else None
    raw_ua = request.headers.get("user-agent")
    user_agent = raw_ua.strip()[:MAX_UA_LEN] if raw_ua and raw_ua.strip() else None
    x_client = (request.headers.get("x-client") or "").strip().lower()
    return RequestContext(ip=ip, user_agent=user_agent, is_mobile=(x_client == "mobile"))


def _extract_token(request: Request) -> tuple[str, Literal["cookie", "bearer"]]:
    auth_header = request.headers.get("authorization")
    if auth_header is not None:
        parts = auth_header.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authorization header.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return parts[1].strip(), "bearer"

    cookie_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip(), "cookie"

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    request: Request,
    user_repo: UserRepository = Depends(get_user_repo),
) -> AuthenticatedPrincipal:
    """
    Authenticate the request via Bearer token or HttpOnly cookie, then verify user state in DB.
    Never falls back to cookies when an Authorization header is present.
    """
    token, auth_method = _extract_token(request)
    try:
        claims = decode_access_token(token)
    except TokenValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = await user_repo.find_auth_by_id(claims.sub)
    if (
        user is None
        or not user.is_active
        or user.deleted_at is not None
        or not user.email_verified
        or claims.ver != user.token_version
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthenticatedPrincipal(user=user, claims=claims, auth_method=auth_method)


def require_role(*roles: UserRole) -> Callable[..., AuthenticatedPrincipal]:
    """
    Default-deny RBAC dependency factory.
    Evaluates the user's current database role (ignoring any JWT role claims).
    """
    if not roles:
        raise ValueError("require_role() must specify at least one allowed role.")
    allowed: FrozenSet[UserRole] = frozenset(roles)

    async def _role_dependency(
        principal: AuthenticatedPrincipal = Depends(get_current_user),
    ) -> AuthenticatedPrincipal:
        if principal.user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions.",
            )
        return principal

    _role_dependency._required_roles = allowed  # type: ignore[attr-defined]
    return _role_dependency
