"""
Admin User Detail & Audited Phone Reveal Routes (Phase 3 Stub — 501).

Note: Mounted before routes/admin.py under /admin so Phase 3 can take over
GET /admin/users with cursor pagination without editing main.py, while
routes/admin.py continues serving GET /admin/users for Phase 2 compatibility
during Stage 0.
"""
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.auth.dependencies import AuthenticatedPrincipal, require_role
from app.schemas import UserRole

router = APIRouter()
_ADMIN_ROLES = (UserRole.ADMIN, UserRole.SUPER_ADMIN)


def _not_implemented() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        content={
            "error": {
                "code": "NOT_IMPLEMENTED",
                "message": "Admin users endpoint is not implemented yet.",
            }
        },
    )


@router.get("/users/{user_id}", tags=["Admin Users"])
async def get_admin_user_detail(
    user_id: str,
    principal: AuthenticatedPrincipal = Depends(require_role(*_ADMIN_ROLES)),
):
    return _not_implemented()


@router.post("/users/{user_id}/reveal-phone", tags=["Admin Users"])
async def reveal_user_phone(
    user_id: str,
    principal: AuthenticatedPrincipal = Depends(require_role(*_ADMIN_ROLES)),
):
    return _not_implemented()
