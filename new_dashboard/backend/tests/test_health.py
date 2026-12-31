"""
Unit test for backend health check endpoints.
Verifies that status is 'ok' or 'degraded', database health is reported safely,
and no sensitive information is leaked.
"""
from fastapi.testclient import TestClient
from app.main import app
from app.config.settings import settings

client = TestClient(app)


def test_root_health():
    """Test top-level /health endpoint."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ("ok", "degraded")
    assert "app" in data
    assert "version" in data
    assert "database" in data
    assert "status" in data["database"]
    assert "database" in data["database"]
    assert data["database"]["database"] == settings.DB_NAME

    # Verify no secrets or credentials leaked
    text = response.text.lower()
    assert "password" not in text
    assert "secret" not in text
    assert "admin:" not in text


def test_api_v1_health():
    """Test versioned /api/v1/health endpoint."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ("ok", "degraded")
    assert data["app"] == "HarvestHub New Dashboard API"
    assert "database" in data
    assert data["database"]["database"] == settings.DB_NAME


def test_root_endpoint():
    """Test / root welcoming endpoint."""
    response = client.get("/")
    assert response.status_code == 200
    assert "health" in response.json()
