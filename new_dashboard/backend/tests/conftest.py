"""
Pytest bootstrap configuration and shared Stage 0 fixtures (Phases 3 & 4).

Sets ephemeral, runtime-generated test environment variables BEFORE importing app.*
so tests never rely on hardcoded secrets or a committed .env file.
Provides shared verified users (customer A, customer B, admin, super_admin),
authenticated async HTTP clients, and a seeded market_prices fixture.
"""
import base64
import os
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import AsyncIterator, Dict, List, Optional

import httpx
import pytest
import pytest_asyncio
from bson import Decimal128, ObjectId
from motor.motor_asyncio import AsyncIOMotorDatabase


def _ephemeral_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


os.environ.setdefault("APP_ENV", "test")
os.environ["MONGODB_URI"] = (
    "mongodb://127.0.0.1:37027" if os.environ.get("HARVEST_COPY_ONLY") == "1"
    else "mongodb://127.0.0.1:27017"
)
os.environ["DB_NAME"] = "hh_test_" + uuid.uuid4().hex
os.environ.setdefault("SUPER_ADMIN_EMAIL", "superadmin.test@example.com")
os.environ.setdefault("FIELD_ENCRYPTION_KEY", _ephemeral_key())
os.environ.setdefault("BLIND_INDEX_KEY", _ephemeral_key())
os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(32))
os.environ.setdefault("CSRF_SECRET", secrets.token_urlsafe(32))
os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("EMAIL_BACKEND", "console")

from app.auth.security import create_access_token, hash_password  # noqa: E402
from app.core.crypto import encrypt_field, phone_blind_index  # noqa: E402
from app.database.connection import close_db, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas import UserRole  # noqa: E402

DEFAULT_TEST_PASSWORD = "Fixture!HarvestHub#2026"


@dataclass(frozen=True)
class TestUserActor:
    """Verified test user with associated profile metadata and Bearer access token."""

    id: str
    email: str
    password: str
    role: UserRole
    full_name: str
    phone: Optional[str]
    district: Optional[str]
    access_token: str


@pytest_asyncio.fixture
async def db_conn() -> AsyncIterator[AsyncIOMotorDatabase]:
    """Initialize isolated MongoDB connection for test execution."""
    db = await init_db()
    if db is None:
        pytest.skip("Local MongoDB server is not running")
    try:
        yield db
    finally:
        await close_db()


async def _spawn_verified_actor(
    db: AsyncIOMotorDatabase,
    *,
    prefix: str,
    role: UserRole,
    full_name: str,
    phone: Optional[str] = None,
    district: Optional[str] = None,
) -> tuple[TestUserActor, ObjectId]:
    tag = uuid.uuid4().hex[:10]
    email = f"{prefix}.{tag}@example.com"
    now = datetime.now(timezone.utc)
    pw_hash = hash_password(DEFAULT_TEST_PASSWORD)

    user_res = await db["users"].insert_one(
        {
            "email": email,
            "password_hash": pw_hash,
            "role": role.value,
            "is_active": True,
            "email_verified": True,
            "failed_login_count": 0,
            "locked_until": None,
            "token_version": 0,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
    )
    user_oid = user_res.inserted_id
    user_id = str(user_oid)

    await db["profiles"].insert_one(
        {
            "owner_id": user_oid,
            "full_name": full_name,
            "phone_enc": encrypt_field(phone) if phone else None,
            "phone_bidx": phone_blind_index(phone) if phone else None,
            "village": None,
            "district": district,
            "state": "Tamil Nadu",
            "land_acres": Decimal128(Decimal("2.50")) if role == UserRole.CUSTOMER else None,
            "preferred_language": "en",
            "consent_accepted": True,
            "consent_version": "1.0",
            "consent_at": now,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
    )

    access_token = create_access_token(user_id, token_version=0)
    actor = TestUserActor(
        id=user_id,
        email=email,
        password=DEFAULT_TEST_PASSWORD,
        role=role,
        full_name=full_name,
        phone=phone,
        district=district,
        access_token=access_token,
    )
    return actor, user_oid


async def _cleanup_actor(db: AsyncIOMotorDatabase, user_oid: ObjectId) -> None:
    uid_str = str(user_oid)
    await db["sales"].delete_many({"owner_id": user_oid})
    await db["profiles"].delete_many({"owner_id": user_oid})
    await db["refresh_tokens"].delete_many({"user_id": user_oid})
    await db["email_verification_tokens"].delete_many({"user_id": user_oid})
    await db["password_reset_tokens"].delete_many({"user_id": user_oid})
    await db["audit_logs"].delete_many({"$or": [{"actor_id": uid_str}, {"target_id": uid_str}]})
    await db["users"].delete_one({"_id": user_oid})


@pytest_asyncio.fixture
async def customer_a(db_conn: AsyncIOMotorDatabase) -> AsyncIterator[TestUserActor]:
    actor, oid = await _spawn_verified_actor(
        db_conn,
        prefix="cust_a",
        role=UserRole.CUSTOMER,
        full_name="Customer A",
        phone="9876543210",
        district="Erode",
    )
    try:
        yield actor
    finally:
        await _cleanup_actor(db_conn, oid)


@pytest_asyncio.fixture
async def customer_b(db_conn: AsyncIOMotorDatabase) -> AsyncIterator[TestUserActor]:
    actor, oid = await _spawn_verified_actor(
        db_conn,
        prefix="cust_b",
        role=UserRole.CUSTOMER,
        full_name="Customer B",
        phone="9123456789",
        district="Salem",
    )
    try:
        yield actor
    finally:
        await _cleanup_actor(db_conn, oid)


@pytest_asyncio.fixture
async def admin_user(db_conn: AsyncIOMotorDatabase) -> AsyncIterator[TestUserActor]:
    actor, oid = await _spawn_verified_actor(
        db_conn,
        prefix="admin",
        role=UserRole.ADMIN,
        full_name="Staff Admin",
    )
    try:
        yield actor
    finally:
        await _cleanup_actor(db_conn, oid)


@pytest_asyncio.fixture
async def super_admin_user(db_conn: AsyncIOMotorDatabase) -> AsyncIterator[TestUserActor]:
    actor, oid = await _spawn_verified_actor(
        db_conn,
        prefix="superadmin",
        role=UserRole.SUPER_ADMIN,
        full_name="Root Super Admin",
    )
    try:
        yield actor
    finally:
        await _cleanup_actor(db_conn, oid)


def _make_async_client(access_token: Optional[str] = None) -> httpx.AsyncClient:
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers=headers,
    )


@pytest_asyncio.fixture
async def client_anon(db_conn: AsyncIOMotorDatabase) -> AsyncIterator[httpx.AsyncClient]:
    async with _make_async_client(None) as client:
        yield client


@pytest_asyncio.fixture
async def client_customer_a(customer_a: TestUserActor) -> AsyncIterator[httpx.AsyncClient]:
    async with _make_async_client(customer_a.access_token) as client:
        yield client


@pytest_asyncio.fixture
async def client_customer_b(customer_b: TestUserActor) -> AsyncIterator[httpx.AsyncClient]:
    async with _make_async_client(customer_b.access_token) as client:
        yield client


@pytest_asyncio.fixture
async def client_admin(admin_user: TestUserActor) -> AsyncIterator[httpx.AsyncClient]:
    async with _make_async_client(admin_user.access_token) as client:
        yield client


@pytest_asyncio.fixture
async def client_super_admin(super_admin_user: TestUserActor) -> AsyncIterator[httpx.AsyncClient]:
    async with _make_async_client(super_admin_user.access_token) as client:
        yield client


@pytest_asyncio.fixture
async def seeded_market_prices(db_conn: AsyncIOMotorDatabase) -> AsyncIterator[List[Dict[str, object]]]:
    """Seed representative scraped market_prices docs into isolated dev DB and clean up after test."""
    now = datetime.now(timezone.utc)
    docs: List[Dict[str, object]] = [
        {
            "commodity_name": "Tomato",
            "category": "Vegetables",
            "district": "Tenkasi",
            "market_name": "Pavoorchatram",
            "price": 30,
            "price_min": None,
            "price_max": None,
            "price_modal": 30,
            "unit": "Kg",
            "variety": "",
            "date_scraped": "2026-08-06",
            "scraped_at": now,
            "source_url": "https://vayalagro.com/example/tomato-06",
        },
        {
            "commodity_name": "Tomato",
            "category": "Vegetables",
            "district": "Tenkasi",
            "market_name": "Pavoorchatram",
            "price": 34,
            "price_min": None,
            "price_max": None,
            "price_modal": 34,
            "unit": "Kg",
            "variety": "",
            "date_scraped": "2026-08-08",
            "scraped_at": now,
            "source_url": "https://vayalagro.com/example/tomato-08",
        },
        {
            "commodity_name": "Onion",
            "category": "Vegetables",
            "district": "Salem",
            "market_name": "Salem City",
            "price": 42,
            "price_min": None,
            "price_max": None,
            "price_modal": 42,
            "unit": "Kg",
            "variety": "",
            "date_scraped": "2026-08-07",
            "scraped_at": now,
            "source_url": "https://vayalagro.com/example/onion-07",
        },
        {
            "commodity_name": "Turmeric",
            "category": "Turmeric",
            "district": "Erode",
            "market_name": "Erode City",
            "price": 14200,
            "price_min": None,
            "price_max": None,
            "price_modal": 14200,
            "unit": "Quintal",
            "variety": "",
            "date_scraped": "2026-08-08",
            "scraped_at": now,
            "source_url": "https://vayalagro.com/example/turmeric-08",
        },
    ]
    res = await db_conn["market_prices"].insert_many(docs)
    inserted_ids = res.inserted_ids
    try:
        yield docs
    finally:
        if inserted_ids:
            await db_conn["market_prices"].delete_many({"_id": {"$in": inserted_ids}})
