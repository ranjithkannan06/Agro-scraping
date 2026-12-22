"""
Profile, Consent, Data Export, and Account Deletion Routes (Phase 3 Stub — 501).
"""
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.auth.dependencies import AuthenticatedPrincipal, require_role
from app.schemas import UserRole

router = APIRouter()
_AUTH_ROLES = (UserRole.CUSTOMER, UserRole.ADMIN, UserRole.SUPER_ADMIN)


def _not_implemented() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        content={
            "error": {
                "code": "NOT_IMPLEMENTED",
                "message": "Profile endpoint is not implemented yet.",
            }
        },
    )


@router.get("/me/profile", tags=["Profile"])
async def get_my_profile(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.put("/me/profile", tags=["Profile"])
async def update_my_profile(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.get("/me/consent", tags=["Profile"])
async def get_my_consent(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.post("/me/consent", tags=["Profile"])
async def update_my_consent(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.get("/me/export", tags=["Profile"])
async def export_my_data(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.delete("/me", tags=["Profile"])
async def request_account_deletion(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.post("/me/cancel-deletion", tags=["Profile"])
async def cancel_account_deletion(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()
