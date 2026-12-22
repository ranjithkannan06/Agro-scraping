"""
Stage 0 Contract, Stub Router, Pricing Interface/Fake, Settings, and Fixture Tests.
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
async def test_stub_routes_501_and_rbac_with_shared_fixtures(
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

    # Public prices endpoints return 501 even unauthenticated
    for path in ("/prices", "/prices/commodities", "/prices/districts", "/prices/markets", "/prices/lookup"):
        assert (await client_anon.get(path)).status_code == 501

    # Private /me/* endpoints require auth (401 anon) and return 501 when authenticated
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
        assert (await getattr(client_customer_a, method)(path)).status_code == 501

    # Admin endpoints enforce admin/super_admin RBAC
    for method, path in (
        ("get", f"/admin/users/{customer_a.id}"),
        ("post", f"/admin/users/{customer_a.id}/reveal-phone"),
    ):
        assert (await getattr(client_anon, method)(path)).status_code == 401
        assert (await getattr(client_customer_b, method)(path)).status_code == 403
        assert (await getattr(client_admin, method)(path)).status_code == 501
        assert (await getattr(client_super_admin, method)(path)).status_code == 501
