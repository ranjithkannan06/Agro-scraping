"""
Customer Sales & Financial Summary Routes (Phase 4 Stub — 501).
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
                "message": "Sales endpoint is not implemented yet.",
            }
        },
    )


@router.post("/me/sales/preview", tags=["Sales"])
async def preview_sale(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.post("/me/sales", tags=["Sales"])
async def create_sale(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.get("/me/sales", tags=["Sales"])
async def list_sales(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.get("/me/sales/{sale_id}", tags=["Sales"])
async def get_sale_detail(
    sale_id: str,
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.put("/me/sales/{sale_id}", tags=["Sales"])
async def update_sale(
    sale_id: str,
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.delete("/me/sales/{sale_id}", tags=["Sales"])
async def delete_sale(
    sale_id: str,
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()


@router.get("/me/summary", tags=["Sales"])
async def get_sales_summary(
    principal: AuthenticatedPrincipal = Depends(require_role(*_AUTH_ROLES)),
):
    return _not_implemented()
