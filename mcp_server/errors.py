"""Consistent MCP tool error mapping from domain exceptions."""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from app.core.errors import DomainError


def raise_tool_error(
    code: str, message: str, *, status_code: int = 400, details: dict[str, Any] | None = None
) -> None:
    """Raise an MCP ToolError carrying a structured JSON error payload."""
    payload = {
        "error": {
            "code": code,
            "message": message,
            "status_code": status_code,
            "details": details or {},
        }
    }
    raise ToolError(json.dumps(payload, default=str))


def domain_error_to_tool_error(exc: DomainError) -> ToolError:
    """Convert a Commerce API DomainError into a structured MCP ToolError."""
    payload = {
        "error": {
            "code": exc.code,
            "message": exc.message,
            "status_code": exc.status_code,
            "details": exc.details,
        }
    }
    return ToolError(json.dumps(payload, default=str))
