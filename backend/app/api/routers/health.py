"""Service health check endpoint."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.health import HealthFeatures, HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
async def get_health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Return structured liveness metadata without exposing secrets or DB credentials."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp=datetime.now(UTC),
        database_backend=settings.database_backend,
        features=HealthFeatures(
            enforce_open_hours=settings.enforce_open_hours,
            llm_provider=settings.llm_provider,
            mcp_mount_path=settings.mcp_mount_path,
        ),
    )
