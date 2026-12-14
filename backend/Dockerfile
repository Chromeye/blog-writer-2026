# Blog Agent API. Built on the host by `deploy/compose.sh build`.
# Settings come from the environment (compose `env_file` + overrides); no .env is copied in.
FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

FROM python:3.12.16-slim
COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1

# The source lives at /app/backend/src, so config.REPO_ROOT resolves to /app.
WORKDIR /app/backend

# Dependencies first, for the layer cache.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev

RUN useradd --system --uid 10001 --no-create-home app
USER app

ENV PATH=/app/backend/.venv/bin:$PATH
EXPOSE 8000
CMD ["uvicorn", "blog_agent.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--timeout-graceful-shutdown", "3"]
