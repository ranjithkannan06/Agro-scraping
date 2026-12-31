"""
Stage 0 Contract, Router, Pricing Interface/Fake, Settings, and Fixture Tests.
"""
import datetime
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from app.config.settings import settings
from app.services import FakePricingService, PriceQuote, PriceUnit, PricingService

CONTRACT_PATH = Path(__file__).resolve().parents[1] / "docs" / "api-contract.yaml"

EXPECTED_CONTRACT_PATHS = {
    "/me/profile": {"get", "put"},
    "/me/consent": {"get", "post"},
    "/me/export": {"get"},
    "/me": {"delete"},
    "/me/cancel-deletion": {"post"},
    "/admin/users": {"get"},
    "/admin/users/{id}": {"get"},
    "/admin/users/{id}/reveal-phone": {"post"},
    "/prices": {"get"},
    "/prices/commodities": {"get"},
    "/prices/districts": {"get"},
    "/prices/markets": {"get"},
    "/prices/lookup": {"get"},
    "/me/sales/preview": {"post"},
    "/me/sales": {"post", "get"},
    "/me/sales/{id}": {"get", "put", "delete"},
    "/me/summary": {"get"},
}


def test_openapi_contract_valid_and_complete():
    assert CONTRACT_PATH.exists(), f"Missing contract file: {CONTRACT_PATH}"
    spec = yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert spec["openapi"] == "3.1.0"

    paths = spec["paths"]
    for path, methods in EXPECTED_CONTRACT_PATHS.items():
        assert path in paths, f"Missing path in contract: {path}"
        for method in methods:
            assert method in paths[path], f"Missing {method.upper()} {path} in contract"
            op = paths[path][method]
            assert "x-allowed-roles" in op, f"Missing x-allowed-roles on {method.upper()} {path}"
            assert "security" in op, f"Missing security on {method.upper()} {path}"
            if path.startswith(("/me", "/admin")):
                success_codes = [c for c in op["responses"] if str(c).startswith("2")]
                assert success_codes
                for code in success_codes:
                    headers = op["responses"][code].get("headers", {})
                    assert "Cache-Control" in headers, f"Missing Cache-Control: no-store on {method.upper()} {path}"

    schemas = spec["components"]["schemas"]
    assert set(schemas["ErrorDetail"]["required"]) >= {"code", "message"}
    assert "field_errors" in schemas["ErrorDetail"]["properties"]
    for paged in ("PaginatedAdminUsers", "PaginatedMarketPrices", "PaginatedSales"):
        assert set(schemas[paged]["required"]) == {"items", "next_cursor"}


def test_stage0_settings_defaults():
    assert settings.CURRENT_CONSENT_VERSION == "1.0"
    assert settings.REVEAL_PHONE_DAILY_LIMIT == 20
    assert settings.DELETION_GRACE_DAYS == 30
    assert settings.PRICE_LOOKBACK_DAYS == 14


@pytest.mark.asyncio
async def test_fake_pricing_service_contract_and_math():
    svc = FakePricingService()
    assert isinstance(svc, PricingService)

    quote = await svc.lookup("Tomato", "Erode", "Erode City", datetime.date(2026, 8, 8))
    assert isinstance(quote, PriceQuote)
    assert quote.price == Decimal("30.00")
    assert quote.price_unit == PriceUnit.KG
    assert svc.compute_total(Decimal("2.3"), "kg", quote.price, quote.price_unit.value) == Decimal("69.00")

    # Unit conversion: 2 quintals = 200 kg -> 200 * 30.00 = 6000.00
    assert svc.compute_total(Decimal("2"), "quintal", Decimal("30.00"), "kg") == Decimal("6000.00")

    # Unknown commodity returns None
    assert await svc.lookup("Saffron", "Salem", "Salem City", datetime.date(2026, 8, 8)) is None


@pytest.mark.asyncio
async def test_routes_and_rbac_with_shared_fixtures(
    client_anon,
    client_customer_a,
    client_customer_b,
    client_admin,
    client_super_admin,
    customer_a,
    customer_b,
    seeded_market_prices,
):
    assert customer_a.id != customer_b.id
    assert len(seeded_market_prices) == 4

    # Authentication gates still run before request-body validation.
    for method, path in (
        ("get", "/me/profile"),
        ("put", "/me/profile"),
        ("get", "/me/consent"),
        ("post", "/me/consent"),
        ("get", "/me/export"),
        ("delete", "/me"),
        ("post", "/me/cancel-deletion"),
        ("post", "/me/sales/preview"),
        ("post", "/me/sales"),
        ("get", "/me/sales"),
        ("get", f"/me/sales/{customer_a.id}"),
        ("put", f"/me/sales/{customer_a.id}"),
        ("delete", f"/me/sales/{customer_a.id}"),
        ("get", "/me/summary"),
    ):
        assert (await getattr(client_anon, method)(path)).status_code == 401


    # Admin endpoints enforce admin/super_admin RBAC
    for method, path in (
        ("get", f"/admin/users/{customer_a.id}"),
        ("post", f"/admin/users/{customer_a.id}/reveal-phone"),
    ):
        assert (await getattr(client_anon, method)(path)).status_code == 401
        assert (await getattr(client_customer_b, method)(path)).status_code == 403
    detail = f"/admin/users/{customer_a.id}"
    for client in (client_admin, client_super_admin):
        masked = (await client.get(detail)).json()
        assert "phone" not in masked and masked["phone_masked"] != customer_a.phone
        response = await client.post(detail + "/reveal-phone", json={"reason": "Requested assistance"})
        assert response.json()["phone"] == customer_a.phone
        assert response.headers["Cache-Control"] == "no-store"

    profile = await client_customer_a.get("/me/profile")
    assert profile.json()["full_name"] == customer_a.full_name
    assert "phone_enc" not in profile.json()
    updated = await client_customer_a.put("/me/profile", json={"district": "Tenkasi"})
    assert updated.json()["district"] == "Tenkasi"
    consent = (await client_customer_a.get("/me/consent")).json()
    accepted = await client_customer_a.post("/me/consent", json={
        "consent_version": consent["current_required_version"], "consent_accepted": True,
    })
    assert not accepted.json()["needs_reconsent"]
    assert (await client_customer_a.delete("/me")).status_code == 202
    assert (await client_customer_a.get("/me/profile")).json()["deletion_scheduled_for"]
    assert (await client_customer_a.post("/me/cancel-deletion")).status_code == 200
    assert (await client_customer_a.post("/me/cancel-deletion")).status_code == 409


@pytest.mark.asyncio
async def test_sale_ledger(client_customer_a, client_customer_b):
    buyer = client_customer_a
    payload = dict(commodity_name="Tomato", market_name="Erode City", district="Erode",
                   sale_date="2025-03-05", quantity="2", unit="quintal")
    preview = await buyer.post("/me/sales/preview", json={
        **payload, "manual_price": "30", "manual_price_unit": "kg",
    })
    assert preview.json()["total_amount"] == "6000.00"
    created = await buyer.post("/me/sales", json={
        **payload, "category": "Vegetables", "price_source": "manual",
        "price_snapshot": "30", "price_unit": "kg",
    })
    assert created.status_code == 201, created.text
    url = "/me/sales/" + created.json()["id"]
    assert (await client_customer_b.get(url)).status_code == 404
    assert (await client_customer_b.delete(url)).status_code == 404
    assert (await buyer.get(url)).json()["total_amount"] == "6000.00"
    assert (await buyer.put(url, json={"quantity": "3"})).json()["total_amount"] == "9000.00"
    assert (await buyer.get("/me/summary")).json()["total_revenue"] == "9000.00"
    assert len((await buyer.get("/me/sales")).json()["items"]) == 1
    export = (await buyer.get("/me/export")).json()
    assert len(export["sales"]) == 1 and "password_hash" not in export["user"]
    assert (await buyer.delete(url)).status_code == 204
    assert (await buyer.get("/me/summary")).json()["total_sales"] == 0


@pytest.mark.asyncio
async def test_public_price_service(monkeypatch):
    import httpx
    from app.main import app

    async def fake_read(self, url, **kwargs):
        if not url.startswith(settings.MARKET_API_URL):
            return await original(self, url, **kwargs)
        data = [{"commodity_name": "Tomato", "district": "Erode", "market_name": "Erode City",
                 "category": "Vegetables", "date_scraped": "2025-03-05", "price": 30,
                 "unit": "Kg"}] if url.endswith("/prices") else ["Example"]
        return httpx.Response(200, request=httpx.Request("GET", url), json={"data": data, "total": 1})

    original = httpx.AsyncClient.get
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_read)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for path in ("districts", "markets", "commodities"):
            assert (await client.get("/prices/" + path)).json()["items"] == ["Example"]
        records = (await client.get("/prices")).json()
        assert records["items"][0]["price"] == "30" and records["next_cursor"] is None
        result = await client.get("/prices/lookup?commodity=Tomato&district=Erode&market=Erode+City&date=2025-03-06")
        assert result.json()["fallback_used"]
        assert result.json()["price_source_date"] == "2025-03-05"
