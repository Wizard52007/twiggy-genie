"""Bearer-token ASGI authentication and session ownership isolation for `/mcp`.

Every incoming HTTP request (POST, GET, DELETE) to `/mcp` must present
`Authorization: Bearer <TOKEN>`. Tokens are verified via the exact same
hashed-token authentication service (`app.services.auth_service.authenticate_bearer_token`)
used by the Commerce REST API.
"""

from __future__ import annotations

import json
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.clock import ClockFn
from app.core.db import DatabaseManager
from app.core.errors import UnauthorizedError
from app.services.auth_service import authenticate_bearer_token

MCP_SESSION_HEADER = b"mcp-session-id"


@dataclass(frozen=True)
class MCPAuthContext:
    """Per-request authenticated identity derived strictly from Bearer token."""

    raw_token: str
    user_id: UUID
    token_id: UUID


_current_auth: ContextVar[MCPAuthContext | None] = ContextVar("twiggy_mcp_auth", default=None)


def set_mcp_auth_context(ctx: MCPAuthContext) -> Token[MCPAuthContext | None]:
    """Bind authenticated caller identity for an in-process or HTTP MCP call."""
    return _current_auth.set(ctx)


def reset_mcp_auth_context(token_handle: Token[MCPAuthContext | None]) -> None:
    """Restore previous ContextVar state after an MCP call completes."""
    _current_auth.reset(token_handle)


def get_current_mcp_auth() -> MCPAuthContext:
    """Return the authenticated caller context set by `MCPBearerAuthMiddleware`."""
    ctx = _current_auth.get()
    if ctx is None:
        msg = "Missing MCP authenticated context; request bypassed bearer middleware."
        raise UnauthorizedError(msg, code="MISSING_TOKEN")
    return ctx


async def _send_json_error(
    send: Send,
    *,
    status_code: int,
    code: str,
    message: str,
    www_authenticate: str | None = None,
) -> None:
    body = json.dumps({"error": {"code": code, "message": message, "details": {}}}).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if www_authenticate is not None:
        headers.append((b"www-authenticate", www_authenticate.encode("ascii")))
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _extract_header(scope: Scope, target: bytes) -> str | None:
    for name, value in scope.get("headers", []):
        if name.lower() == target:
            return value.decode("latin-1")
    return None


def _parse_bearer_token(auth_header: str | None) -> tuple[str | None, str | None, str | None]:
    """Return `(token, error_code, error_message)`."""
    if not auth_header:
        return None, "MISSING_TOKEN", "Missing Authorization Bearer token."
    parts = auth_header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return None, "INVALID_AUTH", "Authorization header must use Bearer <token>."
    return parts[1].strip(), None, None


class MCPBearerAuthMiddleware:
    """Pure ASGI middleware enforcing Bearer auth and session-to-user ownership."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        db_manager: DatabaseManager,
        clock: ClockFn,
    ) -> None:
        self._app = app
        self._db_manager = db_manager
        self._clock = clock
        # Tracks which user owns each active Streamable HTTP Mcp-Session-Id.
        self._session_owners: dict[str, UUID] = {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        method = str(scope.get("method", "")).upper()
        if method == "OPTIONS":
            await self._app(scope, receive, send)
            return

        auth_header = _extract_header(scope, b"authorization")
        raw_token, err_code, err_msg = _parse_bearer_token(auth_header)
        if raw_token is None:
            await _send_json_error(
                send,
                status_code=401,
                code=err_code or "MISSING_TOKEN",
                message=err_msg or "Missing Authorization Bearer token.",
                www_authenticate="Bearer",
            )
            return

        now_utc = self._clock()
        async with self._db_manager.session_factory() as session:
            try:
                principal = await authenticate_bearer_token(
                    session,
                    raw_token,
                    now_utc=now_utc,
                )
            except UnauthorizedError as exc:
                await _send_json_error(
                    send,
                    status_code=401,
                    code=exc.code,
                    message=exc.message,
                    www_authenticate='Bearer error="invalid_token"',
                )
                return
            user_id = principal.user.id
            token_id = principal.token.id

        # Prevent cross-user Streamable HTTP session hijacking.
        incoming_session_id = _extract_header(scope, MCP_SESSION_HEADER)
        if incoming_session_id is not None:
            owner_id = self._session_owners.get(incoming_session_id)
            if owner_id is not None and owner_id != user_id:
                await _send_json_error(
                    send,
                    status_code=404,
                    code="SESSION_NOT_FOUND",
                    message="MCP session not found for authenticated user.",
                )
                return

        async def _send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                for name, value in headers:
                    if name.lower() == MCP_SESSION_HEADER:
                        sid = value.decode("latin-1")
                        if method == "DELETE":
                            self._session_owners.pop(sid, None)
                        else:
                            self._session_owners.setdefault(sid, user_id)
                        break
                if method == "DELETE" and incoming_session_id is not None:
                    status = int(message.get("status", 200))
                    if status < 400:
                        self._session_owners.pop(incoming_session_id, None)
            await send(message)

        token_handle: Any = _current_auth.set(
            MCPAuthContext(raw_token=raw_token, user_id=user_id, token_id=token_id)
        )
        try:
            await self._app(scope, receive, _send_wrapper)
        finally:
            _current_auth.reset(token_handle)
