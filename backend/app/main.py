"""Twiggy Commerce API ASGI entrypoint."""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.routing import Route

from app.ai.base import LLMProvider
from app.ai.orchestrator import AgentOrchestrator
from app.api.routers.agent import router as agent_router
from app.api.routers.auth import router as auth_router
from app.api.routers.cart import router as cart_router
from app.api.routers.catalog import router as catalog_router
from app.api.routers.eval_auth import router as eval_auth_router
from app.api.routers.health import router as health_router
from app.api.routers.orders import router as orders_router
from app.core.clock import ClockFn, system_utc_now
from app.core.config import REPO_ROOT, Settings, get_settings
from app.core.db import DatabaseManager
from app.core.errors import DomainError
from app.services.order_simulator import OrderSimulatorRunner


def _load_mcp_exports():  # type: ignore[no-untyped-def]
    """Import `mcp_server` exports even when launched with `--app-dir backend`."""
    repo_root = str(REPO_ROOT)
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from mcp_server import InProcessMCPToolExecutor, create_mcp_server

    return create_mcp_server, InProcessMCPToolExecutor


def create_app(
    settings: Settings | None = None,
    *,
    clock: ClockFn = system_utc_now,
    llm_provider: LLMProvider | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved = settings or get_settings()
    db_manager = DatabaseManager(resolved)
    simulator = OrderSimulatorRunner(
        lambda: db_manager.session_factory,
        stage_interval_seconds=resolved.order_stage_interval_seconds,
        poll_seconds=resolved.order_simulator_poll_seconds,
        clock=clock,
    )
    create_mcp_server, in_process_executor_cls = _load_mcp_exports()
    mcp_server, mcp_asgi_app = create_mcp_server(
        db_manager=db_manager,
        settings=resolved,
        clock=clock,
    )
    mcp_executor = in_process_executor_cls(mcp_server)
    orchestrator = AgentOrchestrator(
        settings=resolved,
        mcp_executor=mcp_executor,
        provider=llm_provider,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with mcp_server.session_manager.run():
            if resolved.order_simulator_enabled:
                simulator.start()
            try:
                yield
            finally:
                await simulator.stop()
                await db_manager.dispose()

    application = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        debug=resolved.debug,
        lifespan=lifespan,
        docs_url=f"{resolved.api_prefix}/docs",
        redoc_url=f"{resolved.api_prefix}/redoc",
        openapi_url=f"{resolved.api_prefix}/openapi.json",
    )
    application.state.db = db_manager
    application.state.clock = clock
    application.state.simulator = simulator
    application.state.mcp_server = mcp_server
    application.state.mcp_executor = mcp_executor
    application.state.orchestrator = orchestrator

    @application.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    if resolved.cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=resolved.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    prefix = resolved.api_prefix
    application.include_router(health_router, prefix=prefix)
    application.include_router(agent_router, prefix=prefix)
    application.include_router(auth_router, prefix=prefix)
    application.include_router(eval_auth_router, prefix=prefix)
    application.include_router(catalog_router, prefix=prefix)
    application.include_router(cart_router, prefix=prefix)
    application.include_router(orders_router, prefix=prefix)

    mcp_path = resolved.mcp_mount_path.rstrip("/") or "/mcp"
    for path in (mcp_path, f"{mcp_path}/"):
        application.router.routes.append(
            Route(
                path,
                endpoint=mcp_asgi_app,
                methods=["GET", "POST", "DELETE", "OPTIONS"],
                include_in_schema=False,
            )
        )

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: resolved
    return application


app = create_app()
