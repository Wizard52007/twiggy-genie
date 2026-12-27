# Repo-root Dockerfile for Render deployment of Twiggy Genie API + mounted /mcp server.
# Build context MUST be the repository root so `backend/` and sibling `mcp_server/` are both present.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app:/app/backend

WORKDIR /app

# Copy backend package metadata + source first for clean dependency layer caching.
COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY backend/app /app/backend/app
RUN pip install --upgrade pip && pip install /app/backend

# Copy Alembic migrations, seed script, sibling MCP server, and immutable raw catalog.
COPY backend/alembic.ini /app/backend/alembic.ini
COPY backend/alembic /app/backend/alembic
COPY backend/scripts /app/backend/scripts
COPY mcp_server /app/mcp_server
COPY data/raw /app/data/raw

# Run as a non-root user.
RUN useradd --create-home --shell /bin/bash appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
