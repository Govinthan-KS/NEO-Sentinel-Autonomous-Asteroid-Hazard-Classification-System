# =============================================================================
# NEO-Sentinel: Autonomous Asteroid Hazard Classification System
# Production Dockerfile — must live at repository root for HuggingFace Spaces
# Base: python:3.12-slim (minimal, secure)
# Port: 7860 (HuggingFace Spaces default)
# =============================================================================

FROM python:3.12-slim

# ---------------------------------------------------------------------------
# Environment
# PYTHONPATH    — enables `import asteroid_classifier.*` without pip install -e
# POETRY_*      — install deps directly into system Python (no virtualenv in container)
# PYTHONUNBUFFERED — real-time Loguru log streaming in Docker logs
# ---------------------------------------------------------------------------
ENV PYTHONPATH=/app/src \
    POETRY_VIRTUALENVS_CREATE=false \
    POETRY_NO_INTERACTION=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# ---------------------------------------------------------------------------
# System dependencies (minimal — only what slim removes that we need)
# ---------------------------------------------------------------------------
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# ---------------------------------------------------------------------------
# Layer 1: Install Poetry
# Pinned via pip to avoid upstream version drift
# ---------------------------------------------------------------------------
RUN pip install --no-cache-dir "poetry>=2.0,<3.0"

# ---------------------------------------------------------------------------
# Layer 2: Install Python dependencies
# Copy ONLY pyproject.toml + poetry.lock first — this layer is cached
# unless dependencies actually change. Source code changes don't bust it.
# ---------------------------------------------------------------------------
COPY pyproject.toml poetry.lock ./
RUN poetry install --no-interaction --no-ansi --only main --no-root

# ---------------------------------------------------------------------------
# Layer 3: Application source (Layered Architecture compliance)
# src/     — all Python modules
# configs/ — Hydra YAML configs (no hardcoding in source)
# ---------------------------------------------------------------------------
COPY src/ ./src/
COPY configs/ ./configs/

# ---------------------------------------------------------------------------
# Layer 4: Entrypoint script & non-root user hardening
# Start Uvicorn while model and database dependencies initialize independently.
# ---------------------------------------------------------------------------
COPY docker/entrypoint.sh ./entrypoint.sh
COPY docker/release.json ./docker/release.json
RUN chmod +x ./entrypoint.sh \
    && adduser --disabled-password --gecos "" appuser \
    && chown -R appuser:appuser /app

USER appuser

# ---------------------------------------------------------------------------
# Runtime & Healthcheck
# ---------------------------------------------------------------------------
EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD curl -fsS http://localhost:7860/health || exit 1

ENTRYPOINT ["./entrypoint.sh"]
