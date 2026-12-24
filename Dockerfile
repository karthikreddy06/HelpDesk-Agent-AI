FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/backend \
    HF_HOME=/models

WORKDIR /app

COPY pyproject.toml README.md ./
COPY backend ./backend
COPY data ./data

# Install a CPU-only torch build first so the image does not pull CUDA wheels.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
# Phase 1 + Phase 2 runtime dependencies. Tests are installed separately in CI.
RUN pip install --no-cache-dir ".[phase1,phase2]"

EXPOSE 8000 8001

# Compose overrides this for the MCP and ingestion one-shot services.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
