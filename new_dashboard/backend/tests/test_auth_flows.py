"""
Comprehensive Phase 2 Integration & Security Tests against real FastAPI + MongoDB.

Covers Steps 3–10:
- Signup, duplicate signup enumeration protection, consent profile creation, email verification
- Web cookie login (HttpOnly, SameSite, Secure, Path=/auth/refresh, readable CSRF cookie) vs Mobile Bearer JSON
- Double-submit CSRF enforcement (missing -> 403, mismatch -> 403, Bearer exempt, public login/signup/forgot exempt)
- Lockout after 5 failed attempts (15m window), dummy Argon2 verify on unknown emails, unlock after window
- Refresh token rotation & reuse family revocation
- Logout and Logout-all session revocation
- RBAC matrix across public, customer, admin, super_admin + escalation attempts
- Super admin bootstrap only after verification, strictly single super_admin
- Admin promotion, 48h admin invite, demotion immediately invalidating old JWT via token_version
- Forgot password (1h single-use) & Change password revoking all tokens & bumping token_version
- Audit logging verification + zero secret/password/token/raw-PII leaks in responses and logs
"""
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
import pytest_asyncio
from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import ValidationError

from app.auth.dependencies import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    REFRESH_COOKIE_NAME,
    get_email_backend,
)
from app.auth.email import ConsoleEmailBackend
from app.auth.security import create_access_token, hash_opaque_token
from app.config.settings import settings
from app.database.connection import close_db, init_db
from app.main import app
from app.schemas import ProfileCreate, ProfileUpdate, UserRole

STRONG_PASS = "HarvestHub!Secure2026"
STRONG_PASS_2 = "FreshMango!Season2027"


def _extract_token_from_url(url: str) -> str:
    parsed = urlparse(url)
    return parse_qs(parsed.query)["token"][0]


def _parse_set_cookie_headers(response: httpx.Response) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in response.headers.get_list("set-cookie"):
        name = raw.split("=", 1)[0].strip()
        result[name] = raw
    return result


def _scan_text_for_leaks(text: str, forbidden_values: list[str], label: str) -> None:
    for secret in forbidden_values:
        if secret and len(secret) >= 6:
            assert secret not in text, f"Sensitive value leaked in {label}!"


@pytest_asyncio.fixture
async def auth_env():
    """Initialize real isolated MongoDB + capture outgoing emails without printing/logging tokens."""
    db = await init_db()
    if db is None:
        pytest.skip("Local MongoDB server is not running")

    sent_emails: list[dict] = []
    email_backend = ConsoleEmailBackend(on_send=sent_emails.append)
    app.dependency_overrides[get_email_backend] = lambda: email_backend

    run_tag = uuid.uuid4().hex[:10]
    started_at = datetime.now(timezone.utc)
    tracked_emails: set[str] = set()

    def track_email(email: str) -> str:
        tracked_emails.add(email.strip().lower())
        return email.strip().lower()

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            yield {
                "client": client,
                "db": db,
                "sent_emails": sent_emails,
                "run_tag": run_tag,
                "track_email": track_email,
            }
    finally:
        app.dependency_overrides.pop(get_email_backend, None)
        await db["audit_logs"].delete_many(
            {
                "actor_id": "anonymous",
                "user_agent": "python-httpx/0.28.1",
                "created_at": {"$gte": started_at},
            }
        )
        if tracked_emails:
            user_docs = await db["users"].find(
                {"email": {"$in": list(tracked_emails)}},
                {"_id": 1},
            ).to_list(length=200)
            user_ids = [d["_id"] for d in user_docs]
            if user_ids:
                str_ids = [str(uid) for uid in user_ids]
                await db["profiles"].delete_many({"owner_id": {"$in": user_ids}})
                await db["refresh_tokens"].delete_many({"user_id": {"$in": user_ids}})
                await db["email_verification_tokens"].delete_many({"user_id": {"$in": user_ids}})
                await db["password_reset_tokens"].delete_many({"user_id": {"$in": user_ids}})
                await db["audit_logs"].delete_many({"actor_id": {"$in": str_ids}})
                await db["audit_logs"].delete_many({"target_id": {"$in": str_ids}})
                await db["users"].delete_many({"_id": {"$in": user_ids}})
        await close_db()


async def _signup_and_verify(env, email: str, password: str = STRONG_PASS, full_name: str = "Ramesh Farmer", extra_payload: dict | None = None):
    client: httpx.AsyncClient = env["client"]
    env["track_email"](email)
    body = {
        "email": email,
        "password": password,
        "full_name": full_name,
        "consent_accepted": True,
        "consent_version": "v1.0",
    }
    if extra_payload:
        body.update(extra_payload)

    before_len = len(env["sent_emails"])
    r_signup = await client.post("/auth/signup", json=body)
    assert r_signup.status_code == 200
    assert len(env["sent_emails"]) == before_len + 1
    mail = env["sent_emails"][-1]
    assert mail["kind"] == "verify_email"
    verify_token = _extract_token_from_url(mail["url"])

    r_verify = await client.post("/auth/verify-email", json={"token": verify_token})
    assert r_verify.status_code == 200
    return r_signup, r_verify, verify_token


@pytest.mark.asyncio
async def test_full_happy_path_web_cookies_and_mobile_bearer_and_leak_scan(auth_env, caplog):
    caplog.set_level(logging.DEBUG)
    env = auth_env
    client: httpx.AsyncClient = env["client"]
    db = env["db"]
    email = env["track_email"](f"happy.{env['run_tag']}@example.com")

    # 1. Signup -> email verification token stored ONLY as SHA-256 hash
    r_signup, _, verify_token = await _signup_and_verify(env, email, STRONG_PASS, "Kavin Farmer")
    ev_doc = await db["email_verification_tokens"].find_one({"token_hash": hash_opaque_token(verify_token)})
    assert ev_doc is not None
    assert ev_doc["used_at"] is not None
    assert verify_token not in str(ev_doc)

    # Single-use verification: replay fails
    r_replay_verify = await client.post("/auth/verify-email", json={"token": verify_token})
    assert r_replay_verify.status_code == 400

    # Duplicate signup returns IDENTICAL response & status and sends already_registered email
    r_dup = await client.post(
        "/auth/signup",
        json={
            "email": email,
            "password": STRONG_PASS,
            "full_name": "Attacker Name",
            "consent_accepted": True,
            "consent_version": "v1.0",
        },
    )
    assert r_dup.status_code == r_signup.status_code
    assert r_dup.json() == r_signup.json()
    assert env["sent_emails"][-1]["kind"] == "already_registered"
    assert "Attacker Name" not in env["sent_emails"][-1]["body"]

    # 2. Web login -> sets HttpOnly cookies (Path=/auth/refresh on refresh) + readable CSRF cookie
    r_login = await client.post("/auth/login", json={"email": email, "password": STRONG_PASS})
    assert r_login.status_code == 200
    login_body = r_login.json()
    assert set(login_body.keys()) == {"id", "email", "role", "name"}
    assert login_body["role"] == "customer"
    assert login_body["name"] == "Kavin Farmer"

    raw_cookies = _parse_set_cookie_headers(r_login)
    assert "HttpOnly" in raw_cookies[ACCESS_COOKIE_NAME]
    assert "samesite=lax" in raw_cookies[ACCESS_COOKIE_NAME].lower()
    assert "Path=/" in raw_cookies[ACCESS_COOKIE_NAME]

    assert "HttpOnly" in raw_cookies[REFRESH_COOKIE_NAME]
    assert "samesite=lax" in raw_cookies[REFRESH_COOKIE_NAME].lower()
    assert "Path=/auth/refresh" in raw_cookies[REFRESH_COOKIE_NAME]

    assert "HttpOnly" not in raw_cookies[CSRF_COOKIE_NAME]
    assert "samesite=lax" in raw_cookies[CSRF_COOKIE_NAME].lower()

    csrf_cookie = r_login.cookies[CSRF_COOKIE_NAME]

    # 3. GET /auth/me with web cookies
    r_me = await client.get("/auth/me")
    assert r_me.status_code == 200
    assert r_me.json() == login_body

    # 4. Refresh via web cookie + CSRF header
    # Note: httpx stores cookie Path=/auth/refresh, so calling /auth/refresh sends hh_refresh_token automatically
    r_refresh = await client.post("/auth/refresh", headers={CSRF_HEADER_NAME: csrf_cookie})
    assert r_refresh.status_code == 200
    new_csrf = r_refresh.cookies[CSRF_COOKIE_NAME]

    # 5. Logout revokes current family & clears cookies
    r_logout = await client.post("/auth/logout", headers={CSRF_HEADER_NAME: new_csrf})
    assert r_logout.status_code == 200

    # 6. Mobile client login receives JSON tokens (no cookies)
    client.cookies.clear()
    r_mobile = await client.post(
        "/auth/login",
        headers={"X-Client": "mobile"},
        json={"email": email, "password": STRONG_PASS},
    )
    assert r_mobile.status_code == 200
    bundle = r_mobile.json()
    assert bundle["token_type"] == "Bearer"
    assert "access_token" in bundle and "refresh_token" in bundle
    assert ACCESS_COOKIE_NAME not in r_mobile.cookies

    # Verify refresh token stored ONLY hashed in DB
    rt_doc = await db["refresh_tokens"].find_one({"token_hash": hash_opaque_token(bundle["refresh_token"])})
    assert rt_doc is not None
    assert bundle["refresh_token"] not in str(rt_doc)

    # Mobile /auth/me & /auth/refresh & /auth/logout-all
    r_m_me = await client.get("/auth/me", headers={"Authorization": f"Bearer {bundle['access_token']}"})
    assert r_m_me.status_code == 200

    r_m_ref = await client.post(
        "/auth/refresh",
        headers={"X-Client": "mobile"},
        json={"refresh_token": bundle["refresh_token"]},
    )
    assert r_m_ref.status_code == 200
    bundle2 = r_m_ref.json()

    r_logout_all = await client.post(
        "/auth/logout-all",
        headers={"Authorization": f"Bearer {bundle2['access_token']}"},
    )
    assert r_logout_all.status_code == 200

    # Old mobile refresh token fails after logout-all
    r_after_logout_all = await client.post(
        "/auth/refresh",
        headers={"X-Client": "mobile"},
        json={"refresh_token": bundle2["refresh_token"]},
    )
    assert r_after_logout_all.status_code == 401

    # Verify ZERO secrets/passwords/tokens in Python logs!
    _scan_text_for_leaks(
        caplog.text,
        [
            STRONG_PASS,
            verify_token,
            bundle["access_token"],
            bundle["refresh_token"],
            bundle2["access_token"],
            bundle2["refresh_token"],
            settings.JWT_SECRET.get_secret_value(),
            settings.CSRF_SECRET.get_secret_value(),
            settings.FIELD_ENCRYPTION_KEY.get_secret_value(),
        ],
        label="caplog",
    )


@pytest.mark.asyncio
async def test_cookie_secure_flag_in_production_mode(auth_env, monkeypatch):
    env = auth_env
    client: httpx.AsyncClient = env["client"]
    email = env["track_email"](f"prodflag.{env['run_tag']}@example.com")
    await _signup_and_verify(env, email, STRONG_PASS)

    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    r_login = await client.post("/auth/login", json={"email": email, "password": STRONG_PASS})
    assert r_login.status_code == 200
    raw_cookies = _parse_set_cookie_headers(r_login)
    for cookie_name in (ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME, CSRF_COOKIE_NAME):
        assert "; secure" in raw_cookies[cookie_name].lower()


@pytest.mark.asyncio
async def test_csrf_middleware_enforcement_and_exemptions(auth_env):
    env = auth_env
    client: httpx.AsyncClient = env["client"]
    email = env["track_email"](f"csrf.{env['run_tag']}@example.com")
    await _signup_and_verify(env, email, STRONG_PASS)

    # Web login sets cookies
    r_login = await client.post("/auth/login", json={"email": email, "password": STRONG_PASS})
    assert r_login.status_code == 200
    csrf_cookie = r_login.cookies[CSRF_COOKIE_NAME]

    # Missing CSRF header -> 403
    r_missing = await client.post("/auth/logout")
    assert r_missing.status_code == 403

    # Mismatched CSRF header -> 403
    r_mismatch = await client.post("/auth/logout", headers={CSRF_HEADER_NAME: "wrong.token"})
    assert r_mismatch.status_code == 403

    # Forged matching cookie+header without valid CSRF_SECRET HMAC -> 403
    client.cookies.set(CSRF_COOKIE_NAME, "forged.0000")
    r_forged = await client.post("/auth/logout", headers={CSRF_HEADER_NAME: "forged.0000"})
    assert r_forged.status_code == 403

    # Public exempt routes still work without CSRF header
    r_forgot = await client.post("/auth/forgot-password", json={"email": email})
    assert r_forgot.status_code == 200

    # Restore valid CSRF cookie -> logout succeeds
    client.cookies.set(CSRF_COOKIE_NAME, csrf_cookie)
    r_ok = await client.post("/auth/logout", headers={CSRF_HEADER_NAME: csrf_cookie})
    assert r_ok.status_code == 200


@pytest.mark.asyncio
async def test_login_lockout_dummy_verify_and_unverified_block(auth_env, monkeypatch):
    env = auth_env
    client: httpx.AsyncClient = env["client"]
    db = env["db"]

    # 1. Login blocked before email verification
    unverified_email = env["track_email"](f"unver.{env['run_tag']}@example.com")
    await client.post(
        "/auth/signup",
        json={
            "email": unverified_email,
            "password": STRONG_PASS,
            "full_name": "Unverified",
            "consent_accepted": True,
            "consent_version": "v1.0",
        },
    )
    r_unver_login = await client.post("/auth/login", json={"email": unverified_email, "password": STRONG_PASS})
    assert r_unver_login.status_code == 401

    # 2. Unknown email triggers dummy Argon2 verify & returns identical error as wrong password
    dummy_calls = {"count": 0}
    import app.routes.auth as auth_routes

    real_dummy = auth_routes.run_dummy_password_verify

    def spy_dummy(pw: str):
        dummy_calls["count"] += 1
        return real_dummy(pw)

    monkeypatch.setattr(auth_routes, "run_dummy_password_verify", spy_dummy)

    r_unknown = await client.post(
        "/auth/login",
        json={"email": f"nobody.{env['run_tag']}@example.com", "password": "WrongPassword!123"},
    )
    assert dummy_calls["count"] == 1
    assert r_unknown.status_code == 401

    # 3. Verified user: 5 wrong passwords -> 15 min lockout
    email = env["track_email"](f"lock.{env['run_tag']}@example.com")
    await _signup_and_verify(env, email, STRONG_PASS)

    for _ in range(5):
        r_bad = await client.post("/auth/login", json={"email": email, "password": "WrongPassword!123"})
        assert r_bad.status_code == 401
        assert r_bad.json() == r_unknown.json()

    user_doc = await db["users"].find_one({"email": email})
    assert user_doc["failed_login_count"] == 5
    assert user_doc["locked_until"] is not None

    # Correct password is still rejected while locked out
    r_locked = await client.post("/auth/login", json={"email": email, "password": STRONG_PASS})
    assert r_locked.status_code == 401
    assert r_locked.json() == r_unknown.json()

    # Backdate locked_until past expiry -> login succeeds and resets counters
    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {"$set": {"locked_until": datetime.now(timezone.utc) - timedelta(seconds=10)}},
    )
    r_unlocked = await client.post("/auth/login", json={"email": email, "password": STRONG_PASS})
    assert r_unlocked.status_code == 200
    user_after = await db["users"].find_one({"_id": user_doc["_id"]})
    assert user_after["failed_login_count"] == 0
    assert user_after["locked_until"] is None


@pytest.mark.asyncio
async def test_refresh_reuse_detection_revokes_entire_family(auth_env):
    env = auth_env
    client: httpx.AsyncClient = env["client"]
    db = env["db"]
    email = env["track_email"](f"reuse.{env['run_tag']}@example.com")
    await _signup_and_verify(env, email, STRONG_PASS)

    r_login = await client.post(
        "/auth/login",
        headers={"X-Client": "mobile"},
        json={"email": email, "password": STRONG_PASS},
    )
    r1 = r_login.json()["refresh_token"]

    # Rotate R1 -> R2
    r_rot1 = await client.post("/auth/refresh", headers={"X-Client": "mobile"}, json={"refresh_token": r1})
    assert r_rot1.status_code == 200
    r2 = r_rot1.json()["refresh_token"]

    # Replay stolen R1 -> 401 and revokes entire family (including active R2!)
    r_reuse = await client.post("/auth/refresh", headers={"X-Client": "mobile"}, json={"refresh_token": r1})
    assert r_reuse.status_code == 401

    r_r2_after = await client.post("/auth/refresh", headers={"X-Client": "mobile"}, json={"refresh_token": r2})
    assert r_r2_after.status_code == 401

    audit_doc = await db["audit_logs"].find_one({"action": "REFRESH_REUSE_DETECTED", "actor_id": r_login.json()["user"]["id"]})
    assert audit_doc is not None


@pytest.mark.asyncio
async def test_super_admin_bootstrap_admin_lifecycle_rbac_matrix_and_escalation(auth_env, monkeypatch):
    env = auth_env
    client: httpx.AsyncClient = env["client"]
    db = env["db"]

    sa_email = env["track_email"](f"superadmin.{env['run_tag']}@example.com")
    cust_email = env["track_email"](f"customer.{env['run_tag']}@example.com")
    invited_admin_email = env["track_email"](f"invited.admin.{env['run_tag']}@example.com")
    env["track_email"](invited_admin_email)

    monkeypatch.setattr(settings, "SUPER_ADMIN_EMAIL", sa_email)

    # 1. Signup as SUPER_ADMIN_EMAIL -> NOT super_admin before verification!
    client.cookies.clear()
    await client.post(
        "/auth/signup",
        json={
            "email": sa_email,
            "password": STRONG_PASS,
            "full_name": "Root Admin",
            "consent_accepted": True,
            "consent_version": "v1.0",
            "role": "super_admin",  # must be ignored at signup
        },
    )
    sa_before_verify = await db["users"].find_one({"email": sa_email})
    assert sa_before_verify["role"] == "customer"
    assert sa_before_verify["email_verified"] is False

    # Verify email -> now bootstrapped to super_admin (unless one already existed)
    sa_verify_token = _extract_token_from_url(env["sent_emails"][-1]["url"])
    r_sa_ver = await client.post("/auth/verify-email", json={"token": sa_verify_token})
    assert r_sa_ver.status_code == 200
    sa_after_verify = await db["users"].find_one({"email": sa_email})

    existing_sa_count = await db["users"].count_documents({"role": "super_admin"})
    assert existing_sa_count == 1
    assert sa_after_verify["role"] == "super_admin"

    # Attempt to bootstrap a SECOND super_admin -> ignored & audit-logged
    second_sa_email = env["track_email"](f"second.sa.{env['run_tag']}@example.com")
    monkeypatch.setattr(settings, "SUPER_ADMIN_EMAIL", second_sa_email)
    await _signup_and_verify(env, second_sa_email, STRONG_PASS, "Second Candidate")
    second_sa_doc = await db["users"].find_one({"email": second_sa_email})
    assert second_sa_doc["role"] == "customer"
    ignored_audit = await db["audit_logs"].find_one(
        {"actor_id": str(second_sa_doc["_id"]), "action": "SUPER_ADMIN_BOOTSTRAP_IGNORED"}
    )
    assert ignored_audit is not None

    # 2. Signup customer with role="super_admin" in payload -> stays customer!
    await _signup_and_verify(env, cust_email, STRONG_PASS, "Normal Customer", extra_payload={"role": "super_admin"})
    cust_doc = await db["users"].find_one({"email": cust_email})
    assert cust_doc["role"] == "customer"

    # Mass assignment of role on ProfileCreate/ProfileUpdate rejected
    with pytest.raises(ValidationError):
        ProfileCreate(
            full_name="Test",
            phone="9876543210",
            district="Salem",
            consent_version="1.0",
            role="super_admin",
        )
    with pytest.raises(ValidationError):
        ProfileUpdate(role="super_admin")

    # Mobile logins for super_admin and customer
    sa_login = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": sa_email, "password": STRONG_PASS})
    sa_token = sa_login.json()["access_token"]
    cust_login = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": cust_email, "password": STRONG_PASS})
    cust_token = cust_login.json()["access_token"]
    cust_id = cust_login.json()["user"]["id"]
    sa_id = sa_login.json()["user"]["id"]

    # 3. Escalation checks: forged JWT with role="super_admin" claim
    forged_claim_token = create_access_token(cust_id, token_version=cust_doc["token_version"], extra_claims={"role": "super_admin"})
    assert (await client.get("/admin/users", headers={"Authorization": f"Bearer {forged_claim_token}"})).status_code == 403

    bad_sig_token = jwt.encode(
        {"sub": sa_id, "iat": 1, "exp": 9999999999, "jti": "x", "type": "access", "ver": 0, "role": "super_admin"},
        b"attacker-wrong-secret-" * 2,
        algorithm="HS256",
    )
    assert (await client.get("/admin/users", headers={"Authorization": f"Bearer {bad_sig_token}"})).status_code == 401

    # 4. RBAC Matrix: unauthenticated & customer against protected/admin routes
    assert (await client.get("/auth/me")).status_code == 401
    assert (await client.get("/admin/users")).status_code == 401
    assert (await client.post("/admin/admins", json={"email": cust_email})).status_code == 401
    assert (await client.delete(f"/admin/admins/{cust_id}")).status_code == 401

    assert (await client.get("/admin/users", headers={"Authorization": f"Bearer {cust_token}"})).status_code == 403
    assert (await client.post("/admin/admins", headers={"Authorization": f"Bearer {cust_token}"}, json={"email": invited_admin_email})).status_code == 403
    assert (await client.delete(f"/admin/admins/{cust_id}", headers={"Authorization": f"Bearer {cust_token}"})).status_code == 403

    # 5. Super admin invites a NEW admin (48h link) -> invited admin sets password -> logs in as admin
    r_invite = await client.post(
        "/admin/admins",
        headers={"Authorization": f"Bearer {sa_token}"},
        json={"email": invited_admin_email},
    )
    assert r_invite.status_code == 200
    assert r_invite.json()["status"] == "invited"
    invite_token = _extract_token_from_url(env["sent_emails"][-1]["url"])

    # Invited admin cannot log in before setting password
    r_inv_pre = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": invited_admin_email, "password": STRONG_PASS})
    assert r_inv_pre.status_code == 401

    # Accept invite via /auth/reset-password
    r_accept = await client.post("/auth/reset-password", json={"token": invite_token, "new_password": STRONG_PASS})
    assert r_accept.status_code == 200

    adm_login = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": invited_admin_email, "password": STRONG_PASS})
    assert adm_login.status_code == 200
    adm_token = adm_login.json()["access_token"]
    adm_id = adm_login.json()["user"]["id"]
    assert adm_login.json()["user"]["role"] == "admin"

    # Admin can view masked /admin/users, CANNOT create/remove admins
    r_users = await client.get("/admin/users", headers={"Authorization": f"Bearer {adm_token}"})
    assert r_users.status_code == 200
    users_text = r_users.text
    assert cust_email not in users_text
    assert "password_hash" not in users_text
    assert STRONG_PASS not in users_text

    assert (await client.post("/admin/admins", headers={"Authorization": f"Bearer {adm_token}"}, json={"email": cust_email})).status_code == 403
    assert (await client.delete(f"/admin/admins/{adm_id}", headers={"Authorization": f"Bearer {adm_token}"})).status_code == 403

    # 6. Super admin cannot self-demote
    r_self_del = await client.delete(f"/admin/admins/{sa_id}", headers={"Authorization": f"Bearer {sa_token}"})
    assert r_self_del.status_code == 400

    # 7. Super admin demotes admin -> old admin token dies IMMEDIATELY via token_version bump!
    r_demote = await client.delete(f"/admin/admins/{adm_id}", headers={"Authorization": f"Bearer {sa_token}"})
    assert r_demote.status_code == 200
    assert r_demote.json()["role"] == "customer"

    assert (await client.get("/admin/users", headers={"Authorization": f"Bearer {adm_token}"})).status_code == 401
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {adm_token}"})).status_code == 401

    # Super admin promotes verified customer -> admin
    r_promote = await client.post("/admin/admins", headers={"Authorization": f"Bearer {sa_token}"}, json={"email": cust_email})
    assert r_promote.status_code == 200
    assert r_promote.json()["status"] == "promoted"
    # Customer's old token_version token also immediately invalidated on role change
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {cust_token}"})).status_code == 401

    # 8. Cookie-authenticated super_admin calling POST /admin/admins without CSRF -> 403
    await client.post("/auth/login", json={"email": sa_email, "password": STRONG_PASS})
    assert (await client.post("/admin/admins", json={"email": f"x.{env['run_tag']}@example.com"})).status_code == 403
    client.cookies.clear()

    # 9. Inactive / soft-deleted user blocked on both login and existing access token
    await db["users"].update_one({"_id": ObjectId(cust_id)}, {"$set": {"is_active": False}})
    cust_login_inactive = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": cust_email, "password": STRONG_PASS})
    assert cust_login_inactive.status_code == 401
    # Re-enable then soft-delete
    await db["users"].update_one({"_id": ObjectId(cust_id)}, {"$set": {"is_active": True}})
    cust_login_active = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": cust_email, "password": STRONG_PASS})
    active_cust_tok = cust_login_active.json()["access_token"]
    await db["users"].update_one({"_id": ObjectId(cust_id)}, {"$set": {"deleted_at": datetime.now(timezone.utc)}})
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {active_cust_tok}"})).status_code == 401


@pytest.mark.asyncio
async def test_forgot_reset_and_change_password_revoke_sessions_and_bump_version(auth_env):
    env = auth_env
    client: httpx.AsyncClient = env["client"]
    email = env["track_email"](f"pwflow.{env['run_tag']}@example.com")
    await _signup_and_verify(env, email, STRONG_PASS)

    # Forgot password for unknown vs known email returns identical body
    r_unknown = await client.post("/auth/forgot-password", json={"email": f"missing.{env['run_tag']}@example.com"})
    r_known = await client.post("/auth/forgot-password", json={"email": email})
    assert r_unknown.status_code == r_known.status_code == 200
    assert r_unknown.json() == r_known.json()
    reset_token = _extract_token_from_url(env["sent_emails"][-1]["url"])

    # Log in before reset to get an active session
    login1 = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": email, "password": STRONG_PASS})
    acc1 = login1.json()["access_token"]
    ref1 = login1.json()["refresh_token"]

    # Weak password fails policy without consuming reset token
    r_weak = await client.post("/auth/reset-password", json={"token": reset_token, "new_password": "password123"})
    assert r_weak.status_code == 422

    # Valid reset -> succeeds, invalidates acc1 and ref1, single-use
    r_reset = await client.post("/auth/reset-password", json={"token": reset_token, "new_password": STRONG_PASS_2})
    assert r_reset.status_code == 200
    assert (await client.post("/auth/reset-password", json={"token": reset_token, "new_password": STRONG_PASS})).status_code == 400
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {acc1}"})).status_code == 401
    assert (await client.post("/auth/refresh", headers={"X-Client": "mobile"}, json={"refresh_token": ref1})).status_code == 401

    # Old password fails, new password works
    assert (await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": email, "password": STRONG_PASS})).status_code == 401
    login2 = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": email, "password": STRONG_PASS_2})
    assert login2.status_code == 200
    acc2 = login2.json()["access_token"]
    ref2 = login2.json()["refresh_token"]

    # Change password with wrong current password fails
    r_bad_chg = await client.post(
        "/auth/change-password",
        headers={"Authorization": f"Bearer {acc2}"},
        json={"current_password": "WrongPassword!99", "new_password": STRONG_PASS},
    )
    assert r_bad_chg.status_code == 400

    # Valid change password -> revokes acc2 and ref2
    r_chg = await client.post(
        "/auth/change-password",
        headers={"Authorization": f"Bearer {acc2}"},
        json={"current_password": STRONG_PASS_2, "new_password": STRONG_PASS},
    )
    assert r_chg.status_code == 200
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {acc2}"})).status_code == 401
    assert (await client.post("/auth/refresh", headers={"X-Client": "mobile"}, json={"refresh_token": ref2})).status_code == 401


@pytest.mark.asyncio
async def test_audit_logs_contain_no_secrets_or_full_emails(auth_env):
    env = auth_env
    client: httpx.AsyncClient = env["client"]
    db = env["db"]
    email = env["track_email"](f"audittest.{env['run_tag']}@example.com")
    _, _, verify_token = await _signup_and_verify(env, email, STRONG_PASS)

    r_login = await client.post("/auth/login", headers={"X-Client": "mobile"}, json={"email": email, "password": STRONG_PASS})
    uid = r_login.json()["user"]["id"]
    acc = r_login.json()["access_token"]
    ref = r_login.json()["refresh_token"]

    await client.post("/auth/logout", headers={"Authorization": f"Bearer {acc}"})

    logs = await db["audit_logs"].find({"actor_id": uid}).to_list(length=50)
    actions = {doc["action"] for doc in logs}
    assert {"SIGNUP", "EMAIL_VERIFIED", "LOGIN_SUCCESS", "LOGOUT"}.issubset(actions)

    serialized = str(logs)
    assert email not in serialized
    assert STRONG_PASS not in serialized
    assert verify_token not in serialized
    assert acc not in serialized
    assert ref not in serialized
    for doc in logs:
        if "email_masked" in doc.get("metadata", {}):
            assert re.match(r"^[a-z0-9]\*\*\*@", doc["metadata"]["email_masked"])
