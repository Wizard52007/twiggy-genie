"""Application configuration powered by Pydantic Settings."""

from __future__ import annotations

import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"

AppEnv = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LLMProviderName = Literal["mock", "gemini"]


class Settings(BaseSettings):
    """Typed, environment-driven settings shared across API, MCP, and services.

    Pricing constants (`delivery_fee_inr`, `gst_rate`, etc.) are explicit prototype
    assumptions — `data/raw/` contains dish prices only. Never hardcode them
    outside this module.
    """

    model_config = SettingsConfigDict(
        env_file=DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = Field(default="Twiggy Commerce API", min_length=1)
    app_version: str = Field(default="0.1.0", min_length=1)
    app_env: AppEnv = "development"
    debug: bool = False
    log_level: LogLevel = "INFO"
    api_prefix: str = Field(default="/api", pattern=r"^/[a-zA-Z0-9/_-]*$")
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # Database (SQLite locally; Neon PostgreSQL in production)
    database_url: str = Field(default="sqlite+aiosqlite:///./twiggy_dev.db", min_length=1)
    db_echo: bool = False
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout: int = Field(default=30, ge=1, le=120)
    db_pool_recycle: int = Field(default=1800, ge=60)
    db_use_null_pool: bool = False

    # Availability & timezone
    enforce_open_hours: bool = False
    enforce_city_match: bool = True
    default_timezone: str = Field(default="Asia/Kolkata", min_length=1)

    # Pricing & budget (prototype assumptions; applied to final payable amount)
    delivery_fee_inr: int = Field(default=20, ge=0)
    gst_rate: Decimal = Field(default=Decimal("0.05"), ge=Decimal("0"), le=Decimal("1"))
    gst_applies_to_delivery_fee: bool = False
    high_value_confirm_threshold_inr: int = Field(default=2000, gt=0)

    # Auth & evaluation tokens
    eval_token_endpoint_enabled: bool = True
    access_token_ttl_hours: int = Field(default=24, gt=0, le=720)
    preview_token_ttl_minutes: int = Field(default=10, gt=0, le=60)

    # Delivery ETA assumptions (prototype constants; not present in data/raw/)
    delivery_speed_kmph: float = Field(default=20.0, gt=0.0)
    delivery_handoff_minutes: int = Field(default=5, ge=0)

    # Order status simulator (async background loop)
    order_simulator_enabled: bool = True
    order_stage_interval_seconds: float = Field(default=15.0, gt=0.0)
    order_simulator_poll_seconds: float = Field(default=1.0, gt=0.0)

    # Simulated live delivery routing (OSRM with automatic deterministic fallback)
    osrm_enabled: bool = True
    osrm_base_url: str = Field(default="https://router.project-osrm.org")
    osrm_timeout_seconds: float = Field(default=4.0, gt=0.0, le=30.0)

    # MCP server mount path and transport security (Streamable HTTP)
    mcp_mount_path: str = Field(default="/mcp", pattern=r"^/[a-zA-Z0-9/_-]+$")
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    )
    mcp_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:*",
            "http://localhost:*",
            "http://[::1]:*",
        ]
    )

    # AI provider (mock default; Gemini configured via GEMINI_API_KEY & GEMINI_MODEL)
    llm_provider: LLMProviderName = "mock"
    gemini_api_key: str = ""
    gemini_model: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    gemini_timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    gemini_max_retries: int = Field(default=2, ge=0, le=5)
    agent_max_tool_steps: int = Field(default=8, ge=1, le=20)

    @field_validator("cors_origins", "mcp_allowed_hosts", "mcp_allowed_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        """Accept either a JSON array or a comma-separated string of origins."""
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    msg = "CORS_ORIGINS JSON value must be a list of origin strings."
                    raise ValueError(msg)
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in raw.split(",") if item.strip()]
        msg = "CORS_ORIGINS must be a list or comma-separated string."
        raise TypeError(msg)

    @property
    def database_backend(self) -> Literal["sqlite", "postgresql", "other"]:
        """Identify the configured database backend without exposing credentials."""
        url = self.database_url.lower()
        if url.startswith("sqlite"):
            return "sqlite"
        if url.startswith("postgresql") or url.startswith("postgres"):
            return "postgresql"
        return "other"

    @property
    def is_sqlite(self) -> bool:
        return self.database_backend == "sqlite"

    @property
    def is_postgresql(self) -> bool:
        return self.database_backend == "postgresql"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings loaded from environment / `.env`."""
    return Settings()
