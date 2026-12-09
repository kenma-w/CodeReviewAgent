"""Check same-origin dashboard hosting without GitHub or provider requests."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import ConfigurationError
from app.main import create_app
from tests.test_health import _make_test_settings


@pytest.fixture
def dashboard(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text("<html>Dashboard</html>", encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app-hashed.js").write_text("console.log('dashboard')", encoding="utf-8")
    return tmp_path


def test_dashboard_routes_and_assets_share_the_api_origin(dashboard: Path) -> None:
    settings = _make_test_settings().model_copy(update={"frontend_dist_path": dashboard})
    with TestClient(create_app(settings)) as client:
        for path in (
            "/",
            "/?demo=1",
            "/repositories",
            "/repositories/123/settings",
            "/reviews/123",
            "/account",
        ):
            response = client.get(path)
            assert response.status_code == 200
            assert response.text == "<html>Dashboard</html>"
            assert response.headers["Cache-Control"] == "no-cache"
            assert response.headers["X-Frame-Options"] == "DENY"
            assert "script-src 'self'" in response.headers["Content-Security-Policy"]
        head = client.head("/reviews/123")
        assert head.status_code == 200 and not head.content
        asset = client.get("/assets/app-hashed.js")
        assert asset.status_code == 200
        assert "immutable" in asset.headers["Cache-Control"]
        assert client.get("/health/live").json() == {"status": "ok"}
        assert client.get("/api/v1/runtime").json()["analysis_enabled"] is True


def test_dashboard_fallback_does_not_hide_missing_endpoints_or_assets(dashboard: Path) -> None:
    settings = _make_test_settings().model_copy(update={"frontend_dist_path": dashboard})
    with TestClient(create_app(settings)) as client:
        for path in (
            "/api/v1/missing",
            "/api",
            "/health/missing",
            "/health",
            "/assets/missing.js",
            "/reviews/missing.js",
            "/.env",
        ):
            response = client.get(path)
            assert response.status_code == 404
            assert "Dashboard" not in response.text
        assert client.post("/reviews/123").status_code == 405


def test_dashboard_hosting_is_optional_and_requires_a_build(tmp_path: Path) -> None:
    with TestClient(create_app(_make_test_settings())) as client:
        assert client.get("/").status_code == 404
    settings = _make_test_settings().model_copy(update={"frontend_dist_path": tmp_path})
    with pytest.raises(ConfigurationError, match="FRONTEND_DIST_PATH"):
        create_app(settings)
