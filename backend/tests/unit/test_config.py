"""Unit tests for Pydantic Settings configuration defaults and validators."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_default_settings_match_finalized_architecture() -> None:
    settings = Settings(_env_file=None)

    assert settings.is_sqlite is True
    assert settings.is_postgresql is False
    assert settings.database_backend == "sqlite"
    assert settings.enforce_open_hours is False
    assert settings.enforce_city_match is True
    assert settings.delivery_fee_inr == 20
    assert settings.gst_rate == Decimal("0.05")
    assert settings.gst_applies_to_delivery_fee is False
    assert settings.high_value_confirm_threshold_inr == 2000
    assert settings.llm_provider == "mock"
    assert settings.mcp_mount_path == "/mcp"
    assert settings.gemini_api_key == ""


def test_cors_origins_accepts_csv_and_json() -> None:
    csv_settings = Settings(_env_file=None, cors_origins="http://a.test, http://b.test ")
    assert csv_settings.cors_origins == ["http://a.test", "http://b.test"]

    json_settings = Settings(_env_file=None, cors_origins='["http://c.test","http://d.test"]')
    assert json_settings.cors_origins == ["http://c.test", "http://d.test"]


def test_invalid_pricing_or_provider_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, delivery_fee_inr=-1)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, gst_rate=Decimal("1.5"))

    with pytest.raises(ValidationError):
        Settings(_env_file=None, high_value_confirm_threshold_inr=0)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_provider="unknown")  # type: ignore[arg-type]
