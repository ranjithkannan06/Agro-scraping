"""
Double-Submit CSRF Protection Middleware.

Behavior:
- Enforced on state-changing HTTP methods (POST, PUT, PATCH, DELETE) whenever
  authentication is provided via cookies (hh_access_token or hh_refresh_token).
- Uses hmac.compare_digest (via verify_csrf_token) between the readable CSRF cookie
  and the X-CSRF-Token header, plus HMAC verification against CSRF_SECRET.
- Exempts Bearer-authenticated requests (where Authorization: Bearer <token> is used,
  and get_current_user ignores cookies) and public unauthenticated endpoints.
- Requests with neither Bearer header nor auth cookies proceed directly to route
  dependencies (returning 401 on protected endpoints).
"""
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.auth.dependencies import ACCESS_COOKIE_NAME, CSRF_COOKIE_NAME, CSRF_HEADER_NAME, REFRESH_COOKIE_NAME
from app.auth.security import verify_csrf_token

MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PUBLIC_CSRF_EXEMPT_PATHS = frozenset({
    "/auth/signup",
    "/auth/verify-email",
    "/auth/login",
    "/auth/forgot-password",
    "/auth/reset-password",
})


def _has_bearer_authorization(request: Request) -> bool:
    auth = request.headers.get("authorization")
    if not auth:
        return False
    parts = auth.strip().split(" ", 1)
    return len(parts) == 2 and parts[0].lower() == "bearer" and bool(parts[1].strip())


def _has_auth_cookies(request: Request) -> bool:
    return bool(request.cookies.get(ACCESS_COOKIE_NAME) or request.cookies.get(REFRESH_COOKIE_NAME))


class CSRFMiddleware(BaseHTTPMiddleware):
    """Double-submit CSRF middleware for cookie-authenticated mutating requests."""

    async def dispatch(self, request: Request, call_next):
        if request.method.upper() not in MUTATING_METHODS:
            return await call_next(request)

        path = request.url.path.rstrip("/") or "/"
        if path in PUBLIC_CSRF_EXEMPT_PATHS:
            return await call_next(request)

        # Bearer-authenticated requests are exempt (get_current_user never falls back to cookies)
        if _has_bearer_authorization(request):
            return await call_next(request)

        # Only enforce CSRF when authentication comes from cookies
        if not _has_auth_cookies(request):
            return await call_next(request)

        cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
        header_token = request.headers.get(CSRF_HEADER_NAME)
        if not verify_csrf_token(cookie_token, header_token):
            return JSONResponse(
                status_code=403,
                content={"detail": "CSRF token missing or invalid."},
            )

        return await call_next(request)
