"""In-process execution bridge reusing the exact M3 MCP tool registry & guards.

Allows the Genie AI orchestrator (`backend/app/ai/`) to execute the exact same
8 registered MCP tool handlers, strict `additionalProperties: false` checks,
Pydantic schemas, Bearer-token authentication checks, and structured error mapping
WITHOUT making loopback HTTP calls to `http://localhost/mcp`.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from pydantic import BaseModel, ValidationError

from mcp_server.auth import MCPAuthContext, reset_mcp_auth_context, set_mcp_auth_context


@dataclass(frozen=True)
class MCPToolSpec:
    """Tool schema definition exported straight from the live MCP server."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class MCPToolCallResult:
    """Normalized structured result from an in-process MCP tool invocation."""

    tool_name: str
    ok: bool
    duration_ms: float
    data: dict[str, Any] | None = None
    error: dict[str, Any] | None = None


def _extract_error_payload(raw_message: str, *, fallback_code: str) -> dict[str, Any]:
    json_start = raw_message.find("{")
    if json_start != -1:
        try:
            parsed = json.loads(raw_message[json_start:])
            if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
                return dict(parsed["error"])
        except json.JSONDecodeError:
            pass
    return {
        "code": fallback_code,
        "message": raw_message,
        "status_code": 422,
        "details": {},
    }


def _to_json_dict(result: Any) -> dict[str, Any]:
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json")
    if isinstance(result, dict):
        return json.loads(json.dumps(result, default=str))
    return {"result": result}


class InProcessMCPToolExecutor:
    """Executes M3 MCP tool handlers in-process under an authenticated user context."""

    def __init__(self, server: MCPServer) -> None:
        self._server = server

    def list_tool_specs(self) -> list[MCPToolSpec]:
        tool_manager = getattr(self._server, "_tool_manager", None)
        if tool_manager is None:
            return []
        specs: list[MCPToolSpec] = []
        for tool in tool_manager.list_tools():
            params = getattr(tool, "parameters", None)
            specs.append(
                MCPToolSpec(
                    name=tool.name,
                    description=tool.description or "",
                    input_schema=dict(params) if isinstance(params, dict) else {"type": "object"},
                )
            )
        return specs

    async def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        raw_token: str,
        user_id: UUID,
        token_id: UUID,
    ) -> MCPToolCallResult:
        """Invoke a registered MCP tool strictly under the authenticated caller."""
        start = time.perf_counter()
        tool_manager = getattr(self._server, "_tool_manager", None)
        if tool_manager is None or tool_manager.get_tool(tool_name) is None:
            elapsed = (time.perf_counter() - start) * 1000.0
            return MCPToolCallResult(
                tool_name=tool_name,
                ok=False,
                duration_ms=round(elapsed, 2),
                error={
                    "code": "UNKNOWN_TOOL",
                    "message": f"Unknown tool '{tool_name}'.",
                    "status_code": 404,
                    "details": {"tool": tool_name},
                },
            )

        ctx_handle = set_mcp_auth_context(
            MCPAuthContext(raw_token=raw_token, user_id=user_id, token_id=token_id)
        )
        try:
            raw_result = await tool_manager.call_tool(
                tool_name,
                arguments,
                context=None,
                convert_result=False,
            )
            elapsed = (time.perf_counter() - start) * 1000.0
            return MCPToolCallResult(
                tool_name=tool_name,
                ok=True,
                duration_ms=round(elapsed, 2),
                data=_to_json_dict(raw_result),
            )
        except ToolError as exc:
            elapsed = (time.perf_counter() - start) * 1000.0
            return MCPToolCallResult(
                tool_name=tool_name,
                ok=False,
                duration_ms=round(elapsed, 2),
                error=_extract_error_payload(str(exc), fallback_code="TOOL_ERROR"),
            )
        except ValidationError as exc:
            elapsed = (time.perf_counter() - start) * 1000.0
            return MCPToolCallResult(
                tool_name=tool_name,
                ok=False,
                duration_ms=round(elapsed, 2),
                error={
                    "code": "INVALID_ARGUMENTS",
                    "message": "Tool arguments failed schema validation.",
                    "status_code": 422,
                    "details": {"errors": exc.errors()},
                },
            )
        except UnexpectedToolError as exc:
            elapsed = (time.perf_counter() - start) * 1000.0
            return MCPToolCallResult(
                tool_name=tool_name,
                ok=False,
                duration_ms=round(elapsed, 2),
                error=_extract_error_payload(str(exc), fallback_code="TOOL_INTERNAL_ERROR"),
            )
        finally:
            reset_mcp_auth_context(ctx_handle)
