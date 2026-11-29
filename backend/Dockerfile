# ==============================================================================
# Production Dockerfile for KTU AI Backend Service
# Optimized for cloud deployment (Cloud Run, ECS, Fly.io, etc.)
# ==============================================================================
FROM python:3.11-slim as builder

WORKDIR /app

# Install build dependencies if needed for compiling C extensions
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt


# Final Runtime Stage
FROM python:3.11-slim as runner

WORKDIR /app

# Ensure security: run as non-root user
RUN groupadd -r appgroup && useradd -r -g appgroup -d /app -s /sbin/nologin appuser

# Set runtime environment
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/home/appuser/.local/bin:$PATH" \
    PORT=8000

# Copy installed dependencies from builder
COPY --chown=appuser:appgroup --from=builder /root/.local /home/appuser/.local

# Copy application source code
COPY --chown=appuser:appgroup . .

USER appuser

EXPOSE 8000

# Support dynamic PORT environment variable provided by cloud hosts
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2"]
