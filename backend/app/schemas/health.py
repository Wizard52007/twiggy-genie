"""Health endpoint response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthFeatures(BaseModel):
    """Non-sensitive runtime configuration indicators."""

    model_config = ConfigDict(extra="forbid")

    enforce_open_hours: bool
    llm_provider: Literal["mock", "gemini"]
    mcp_mount_path: str


class HealthResponse(BaseModel):
    """Structured response returned by `GET /api/health`."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    service: str
    version: str
    environment: Literal["development", "test", "staging", "production"]
    timestamp: datetime
    database_backend: Literal["sqlite", "postgresql", "other"]
    features: HealthFeatures
