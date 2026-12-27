"""Isolated temporary SQLite environment and protected-data integrity guards."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.ai.base import LLMProvider
from app.core.config import REPO_ROOT, Settings
from app.core.db import create_engine_from_url, create_session_factory
from app.main import create_app
from scripts.seed import DEFAULT_DATA_DIR, seed_database

RAW_DIR = REPO_ROOT / "data" / "raw"
DEV_SQLITE_PATH = REPO_ROOT / "twiggy_dev.db"


class MutableClock:
    """Deterministic UTC clock injected into FastAPI app + MCP + order simulator."""

    def __init__(self, initial: datetime | None = None) -> None:
        # 13:00 IST (07:30 UTC) — midday window inside most restaurant open hours.
        self.current = (initial or datetime(2026, 12, 27, 7, 30, 0, tzinfo=UTC)).astimezone(UTC)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current = self.current + timedelta(**kwargs)


@dataclass(frozen=True)
class ProtectedSnapshot:
    raw_hashes: dict[str, str]
    dev_db_exists: bool
    dev_db_counts: dict[str, int] | None


def snapshot_protected_data() -> ProtectedSnapshot:
    """Capture read-only SHA-256 hashes of `data/raw/` and row counts of `twiggy_dev.db`."""
    hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(RAW_DIR.iterdir())
        if p.is_file()
    }
    exists = DEV_SQLITE_PATH.is_file()
    counts: dict[str, int] | None = None
    if exists:
        conn = sqlite3.connect(f"file:{DEV_SQLITE_PATH.as_posix()}?mode=ro", uri=True)
        try:
            cur = conn.cursor()
            tables = [
                "restaurants",
                "dishes",
                "users",
                "conversations",
                "orders",
                "order_tracking",
            ]
            counts = {}
            for tbl in tables:
                row = cur.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?",
                    (tbl,),
                ).fetchone()
                if row and row[0] == 1:
                    counts[tbl] = int(cur.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
        finally:
            conn.close()
    return ProtectedSnapshot(raw_hashes=hashes, dev_db_exists=exists, dev_db_counts=counts)


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"db_url={db_url}"]})()
    return cfg


@dataclass
class EvalEnvironment:
    app: object
    db_url: str
    clock: MutableClock
    settings: Settings
    temp_dir: Path


@asynccontextmanager
async def isolated_eval_env(
    *,
    llm_provider_name: str = "mock",
    llm_provider: LLMProvider | None = None,
    gemini_api_key: str = "",
    gemini_model: str = "gemini-3.5-flash-lite",
    enforce_open_hours: bool = False,
) -> AsyncIterator[EvalEnvironment]:
    """Create a fresh temporary SQLite DB, migrate, seed, mount app, and dispose cleanly.

    Never reads `.env`'s `DATABASE_URL`, `NEON_DIRECT_URL`, or `NEON_POOLED_URL`.
    """
    with tempfile.TemporaryDirectory(prefix="twiggy_eval_") as tmp_str:
        tmp_dir = Path(tmp_str)
        db_path = tmp_dir / "eval.db"
        db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"

        # Hard safety guard: refuse non-temp or PostgreSQL URLs.
        resolved_db = db_path.resolve()
        if resolved_db == DEV_SQLITE_PATH.resolve() or "postgres" in db_url.lower():
            raise RuntimeError("Evaluation runner refused to target a protected database.")

        # Apply migrations 0001 -> 0003 in a worker thread (alembic/env.py calls asyncio.run()).
        await asyncio.to_thread(command.upgrade, _alembic_config(db_url), "head")
        seed_engine = create_engine_from_url(db_url)
        try:
            seed_factory = create_session_factory(seed_engine)
            async with seed_factory() as session:
                summary = await seed_database(session, data_dir=DEFAULT_DATA_DIR)
            if summary.restaurants_total_in_db != 120 or summary.dishes_total_in_db != 3000:
                raise RuntimeError(
                    "Unexpected eval seed counts: "
                    f"{summary.restaurants_total_in_db}/{summary.dishes_total_in_db}"
                )
        finally:
            await seed_engine.dispose()

        clock = MutableClock()
        settings = Settings(
            _env_file=None,
            app_env="test",
            debug=False,
            database_url=db_url,
            order_simulator_enabled=False,
            osrm_enabled=False,
            enforce_open_hours=enforce_open_hours,
            eval_token_endpoint_enabled=True,
            llm_provider=llm_provider_name,  # type: ignore[arg-type]
            gemini_api_key=gemini_api_key,
            gemini_model=gemini_model,
            gemini_max_retries=0,
            mcp_allowed_hosts=["127.0.0.1:*", "localhost:*", "testserver", "test"],
            mcp_allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://testserver"],
        )
        app = create_app(settings=settings, clock=clock, llm_provider=llm_provider)
        try:
            yield EvalEnvironment(
                app=app,
                db_url=db_url,
                clock=clock,
                settings=settings,
                temp_dir=tmp_dir,
            )
        finally:
            await app.state.db.dispose()
