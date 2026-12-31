"""
Database-Layer Repository Dependency Providers.

Lives inside app/database/ so app/auth/, app/routes/, and app/services/ never
import pymongo/motor/bson or call get_database() directly.
"""
from fastapi import Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.database.connection import get_database
from app.repositories import (
    AdminUserRepository,
    AuditRepository,
    PasswordResetTokenRepository,
    ProfileRepository,
    SalesRepository,
    RefreshTokenRepository,
    UserRepository,
    VerificationTokenRepository,
)


async def require_database() -> AsyncIOMotorDatabase:
    """Return initialized MongoDB database or raise HTTP 503 if disconnected."""
    db = get_database()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection is unavailable.",
        )
    return db


def get_user_repo(db: AsyncIOMotorDatabase = Depends(require_database)) -> UserRepository:
    return UserRepository(db["users"])


def get_admin_user_repo(db: AsyncIOMotorDatabase = Depends(require_database)) -> AdminUserRepository:
    return AdminUserRepository(db["users"], db["profiles"])


def get_profile_repo_factory(db: AsyncIOMotorDatabase = Depends(require_database)):
    def _for_owner(owner_id: str) -> ProfileRepository:
        return ProfileRepository(db["profiles"], owner_id)
    return _for_owner


def get_refresh_token_repo(db: AsyncIOMotorDatabase = Depends(require_database)) -> RefreshTokenRepository:
    return RefreshTokenRepository(db["refresh_tokens"])


def get_verification_token_repo(db: AsyncIOMotorDatabase = Depends(require_database)) -> VerificationTokenRepository:
    return VerificationTokenRepository(db["email_verification_tokens"])


def get_password_reset_token_repo(db: AsyncIOMotorDatabase = Depends(require_database)) -> PasswordResetTokenRepository:
    return PasswordResetTokenRepository(db["password_reset_tokens"])


def get_audit_repo(db: AsyncIOMotorDatabase = Depends(require_database)) -> AuditRepository:
    return AuditRepository(db["audit_logs"])


def get_sales_repo_factory(db: AsyncIOMotorDatabase = Depends(require_database)):
    def _for_owner(owner_id: str) -> SalesRepository:
        return SalesRepository(db["sales"], owner_id)
    return _for_owner
