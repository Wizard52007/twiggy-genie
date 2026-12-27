"""Unit tests for M6 Neon PostgreSQL driver, URL normalization, pooling, and DDL parity."""

from __future__ import annotations

import ssl
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.pool import NullPool, QueuePool

from app.core.config import REPO_ROOT, Settings
from app.core.db import create_engine_from_url, normalize_database_url

EXPECTED_TABLES = (
    "restaurants",
    "users",
    "addresses",
    "auth_tokens",
    "carts",
    "dishes",
    "user_profiles",
    "cart_items",
    "confirmations",
    "orders",
    "order_events",
    "order_items",
    "conversations",
    "messages",
    "order_tracking",
)


@pytest.mark.parametrize(
    "raw_url",
    [
        "postgres://twiggy_user:s3cr3t@ep-cool-river.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
        "postgresql://twiggy_user:s3cr3t@ep-cool-river.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
        "postgresql+asyncpg://twiggy_user:s3cr3t@ep-cool-river.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
    ],
)
def test_normalize_neon_direct_url_schemes_and_tls(raw_url: str) -> None:
    cfg = normalize_database_url(raw_url)

    assert cfg.backend == "postgresql"
    assert cfg.url.drivername == "postgresql+asyncpg"
    assert "sslmode" not in cfg.url.query
    assert "channel_binding" not in cfg.url.query
    assert cfg.is_pooled_neon is False
    assert "statement_cache_size" not in cfg.connect_args
    assert "prepared_statement_cache_size" not in cfg.connect_args

    ssl_ctx = cfg.connect_args["ssl"]
    assert isinstance(ssl_ctx, ssl.SSLContext)
    assert ssl_ctx.verify_mode == ssl.CERT_REQUIRED
    assert ssl_ctx.check_hostname is True
    assert "s3cr3t" not in cfg.safe_url_for_logs
    assert "***" in cfg.safe_url_for_logs


def test_normalize_neon_pooler_disables_statement_caches() -> None:
    raw_url = (
        "postgresql://user:pass@ep-cool-river-POOLER.us-east-2.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require&application_name=twiggy"
    )
    cfg = normalize_database_url(raw_url)

    assert cfg.url.drivername == "postgresql+asyncpg"
    assert cfg.is_pooled_neon is True
    assert cfg.connect_args["statement_cache_size"] == 0
    assert cfg.connect_args["prepared_statement_cache_size"] == 0
    assert isinstance(cfg.connect_args["ssl"], ssl.SSLContext)
    assert cfg.url.query["application_name"] == "twiggy"
    assert "sslmode" not in cfg.url.query
    assert "channel_binding" not in cfg.url.query
    assert "pass" not in cfg.safe_url_for_logs


def test_normalize_sslmode_variants() -> None:
    disable_cfg = normalize_database_url("postgresql://u:p@localhost:5432/db?sslmode=disable")
    assert disable_cfg.connect_args["ssl"] is False

    prefer_cfg = normalize_database_url("postgresql://u:p@localhost:5432/db?sslmode=prefer")
    assert prefer_cfg.connect_args["ssl"] == "prefer"

    allow_cfg = normalize_database_url("postgresql://u:p@localhost:5432/db?sslmode=allow")
    assert allow_cfg.connect_args["ssl"] == "allow"

    verify_ca_cfg = normalize_database_url(
        "postgresql://u:p@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=verify-ca"
    )
    ca_ctx = verify_ca_cfg.connect_args["ssl"]
    assert isinstance(ca_ctx, ssl.SSLContext)
    assert ca_ctx.verify_mode == ssl.CERT_REQUIRED
    assert ca_ctx.check_hostname is False

    verify_full_cfg = normalize_database_url(
        "postgresql://u:p@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=verify-full"
    )
    full_ctx = verify_full_cfg.connect_args["ssl"]
    assert isinstance(full_ctx, ssl.SSLContext)
    assert full_ctx.verify_mode == ssl.CERT_REQUIRED
    assert full_ctx.check_hostname is True

    with pytest.raises(ValueError, match="Unsupported sslmode"):
        normalize_database_url("postgresql://u:p@localhost:5432/db?sslmode=bogus")


def test_normalize_bare_neon_defaults_to_tls_and_local_stays_plain() -> None:
    bare_neon = normalize_database_url("postgresql://u:p@ep-example.us-east-2.aws.neon.tech/neondb")
    assert isinstance(bare_neon.connect_args["ssl"], ssl.SSLContext)

    explicit_ssl = normalize_database_url(
        "postgresql+asyncpg://u:p@ep-example.us-east-2.aws.neon.tech/neondb?ssl=require"
    )
    assert "ssl" not in explicit_ssl.connect_args
    assert explicit_ssl.url.query["ssl"] == "require"

    local_pg = normalize_database_url("postgresql://u:p@localhost:5432/twiggy")
    assert local_pg.connect_args == {}
    assert local_pg.is_pooled_neon is False


def test_normalize_sqlite_preserved() -> None:
    cfg = normalize_database_url("sqlite+aiosqlite:///./twiggy_dev.db")
    assert cfg.backend == "sqlite"
    assert cfg.url.drivername == "sqlite+aiosqlite"
    assert cfg.connect_args == {"timeout": 30}
    assert cfg.is_pooled_neon is False


@pytest.mark.parametrize(
    "raw_url",
    [
        "postgres://u:p@localhost:5432/db",
        "postgresql://u:p@localhost:5432/db",
        "postgresql+asyncpg://u:p@localhost:5432/db",
    ],
)
def test_settings_database_backend_recognizes_postgres_schemes(raw_url: str) -> None:
    settings = Settings(_env_file=None, database_url=raw_url)
    assert settings.database_backend == "postgresql"
    assert settings.is_postgresql is True
    assert settings.is_sqlite is False


def test_create_engine_from_url_postgres_pool_and_null_pool() -> None:
    import asyncpg  # noqa: F401  (verify async driver installed)

    pooled_url = (
        "postgresql://u:p@ep-test-pooler.us-east-2.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    settings = Settings(
        _env_file=None,
        database_url=pooled_url,
        db_pool_size=3,
        db_max_overflow=7,
        db_pool_timeout=45,
        db_pool_recycle=900,
    )
    engine = create_engine_from_url(pooled_url, settings=settings)
    assert engine.dialect.name == "postgresql"
    assert engine.dialect.driver == "asyncpg"
    pool = engine.sync_engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.size() == 3
    assert pool._max_overflow == 7
    assert pool._timeout == 45
    assert pool._recycle == 900

    null_settings = Settings(_env_file=None, database_url=pooled_url, db_use_null_pool=True)
    null_engine = create_engine_from_url(pooled_url, settings=null_settings)
    assert isinstance(null_engine.sync_engine.pool, NullPool)


def test_alembic_offline_postgresql_upgrade_and_downgrade_sql() -> None:
    alembic_ini = Path(REPO_ROOT) / "backend" / "alembic.ini"
    neon_url = (
        "postgresql://placeholder:placeholder@ep-test-pooler.us-east-2.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )

    upgrade = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(alembic_ini),
            "-x",
            f"db_url={neon_url}",
            "upgrade",
            "head",
            "--sql",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    sql_up = upgrade.stdout
    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE {table} (" in sql_up
    assert "JSONB" in sql_up
    assert "UUID" in sql_up
    assert "BIGINT" in sql_up
    assert "TIMESTAMP WITH TIME ZONE" in sql_up
    assert "CONSTRAINT ck_" in sql_up
    assert "CONSTRAINT fk_" in sql_up
    assert "CONSTRAINT uq_" in sql_up
    assert "CREATE INDEX ix_" in sql_up
    # Ensure duplicate dish names per restaurant remain permitted
    assert "UNIQUE (restaurant_id, name)" not in sql_up

    downgrade = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(alembic_ini),
            "-x",
            f"db_url={neon_url}",
            "downgrade",
            "0003_order_delivery_tracking:base",
            "--sql",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    sql_down = downgrade.stdout
    for table in EXPECTED_TABLES:
        assert f"DROP TABLE {table};" in sql_down
    assert sql_down.index("DROP TABLE order_tracking;") < sql_down.index("DROP TABLE orders;")
    assert sql_down.index("DROP TABLE messages;") < sql_down.index("DROP TABLE conversations;")
    assert sql_down.index("DROP TABLE order_items;") < sql_down.index("DROP TABLE orders;")
    assert sql_down.index("DROP TABLE dishes;") < sql_down.index("DROP TABLE restaurants;")
