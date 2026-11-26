# =============================================================================
# Stage 1: Build the J.A.R.V.I.S. Second Brain React Dashboard
# =============================================================================
FROM node:22-alpine AS ui-builder

WORKDIR /web
COPY web/package*.json ./
RUN npm ci

COPY web/ ./
RUN npm run build

# =============================================================================
# Stage 2: Production Python Backend & Conscious Engine
# =============================================================================
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies (build-essential, libpq for PostgreSQL, curl for healthchecks, docker CLI for sandboxing)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    curl \
    git \
    docker.io \
    && rm -rf /var/lib/apt/lists/*

# Install Python requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code and config
COPY pyproject.toml .
COPY src/ ./src/
COPY config/ ./config/

# Copy compiled production UI assets from Stage 1
COPY --from=ui-builder /frontend/dist/ ./frontend/dist/
COPY --from=ui-builder /frontend/dist/ ./frontend/

# Run as an unprivileged user. The workspace stays writable because the agent's
# file tools work inside it; /app/data is the durable state volume.
RUN useradd --create-home --uid 10001 nexus \
    && mkdir -p /app/data \
    && chown -R nexus:nexus /app

ENV PYTHONPATH=/app/src
ENV PYTHONUNBUFFERED=1
# One process: the default in-memory event bus and session state live in it.
ENV WEB_CONCURRENCY=1
ENV NEXUS_TODO_FILE=/app/data/todos.json

USER nexus

# Give uvicorn's shutdown the same window compose allows the container.
STOPSIGNAL SIGTERM

EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=5s --start-period=10s --retries=3 \
  CMD-SHELL curl -f "http://localhost:${PORT:-8000}/healthz" || exit 1

# Honor $PORT (Render, Railway) and fall back to 8000 locally. One worker:
# the default in-memory event bus and session state live in this process.
CMD ["sh", "-c", "uvicorn nexus.infrastructure.api.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
