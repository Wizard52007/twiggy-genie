"""Shared pytest fixtures for M0 backend tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated test settings independent of any local `.env` file."""
    return Settings(
        _env_file=None,
        app_env="test",
        debug=False,
        database_url="sqlite+aiosqlite:///:memory:",
        enforce_open_hours=False,
        llm_provider="mock",
    )


@pytest.fixture
async def async_client(test_settings: Settings) -> AsyncIterator[AsyncClient]:
    """Provide an async HTTPX client wired directly to the FastAPI ASGI app."""
    app = create_app(settings=test_settings)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
