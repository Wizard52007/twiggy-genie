"""Tests for `GET /api/health`."""

from __future__ import annotations

from datetime import datetime

from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app
from app.schemas.health import HealthResponse


async def test_health_endpoint_returns_structured_ok(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    parsed = HealthResponse.model_validate(payload)

    assert parsed.status == "ok"
    assert parsed.service == "Twiggy Commerce API"
    assert parsed.version == "0.1.0"
    assert parsed.environment == "test"
    assert isinstance(parsed.timestamp, datetime)
    assert parsed.timestamp.tzinfo is not None
    assert parsed.database_backend == "sqlite"
    assert parsed.features.enforce_open_hours is False
    assert parsed.features.llm_provider == "mock"
    assert parsed.features.mcp_mount_path == "/mcp"

    # Ensure no credentials or secret field names leak in health output
    serialized = response.text.lower()
    assert "api_key" not in serialized
    assert "password" not in serialized
    assert "database_url" not in serialized


async def test_health_endpoint_reflects_overridden_settings() -> None:
    custom = Settings(
        _env_file=None,
        app_name="Twiggy Staging Check",
        app_env="staging",
        database_url="postgresql+asyncpg://user:secret@db.example/neondb?ssl=require",
        enforce_open_hours=True,
        llm_provider="gemini",
        mcp_mount_path="/mcp",
    )
    app = create_app(settings=custom)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "Twiggy Staging Check"
    assert body["environment"] == "staging"
    assert body["database_backend"] == "postgresql"
    assert body["features"]["enforce_open_hours"] is True
    assert body["features"]["llm_provider"] == "gemini"
    assert "secret" not in response.text
