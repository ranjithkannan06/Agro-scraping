"""API routes package (Phases 2, 3, and 4)."""
from app.routes.auth import router as auth_router
from app.routes.admin import router as admin_router
from app.routes.admin_users import router as admin_users_router
from app.routes.profile import router as profile_router
from app.routes.prices import router as prices_router
from app.routes.sales import router as sales_router

__all__ = [
    "auth_router",
    "admin_router",
    "admin_users_router",
    "profile_router",
    "prices_router",
    "sales_router",
]
