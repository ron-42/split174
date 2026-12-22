FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.13-slim AS base
# git is needed by the release check. It never runs code from the repo.
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 AGNO_TELEMETRY=false \
    UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy PATH=/srv/.venv/bin:$PATH
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

FROM base AS test
RUN uv sync --frozen --no-cache
COPY app app
COPY evals evals
COPY tests tests
CMD ["sh", "-c", "ruff check . && ruff format --check . && pytest && python -m evals.run --replay"]

FROM base AS runtime
COPY app app
COPY evals evals
RUN useradd --uid 10001 --no-create-home split174 \
 && mkdir -p /data/tmp && chown -R split174 /data
# /data is the only writable place, so temporary files go there too.
ENV DATA_DIR=/data HOME=/data TMPDIR=/data/tmp
USER split174
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --start-interval=1s --retries=3 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"]
# Open live views get 5 seconds to close, which leaves time to mark running cases.
# No access log, because client links are secrets and would end up in it.
# One worker only: the queue and the limits live in this process's memory.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", "--timeout-graceful-shutdown", "5", "--no-access-log"]
