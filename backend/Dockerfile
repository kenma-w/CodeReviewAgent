FROM ghcr.io/astral-sh/uv:latest AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock backend/README.md ./
RUN uv sync --locked --no-dev
RUN useradd --create-home appuser
COPY --chown=appuser:appuser backend/app ./app
COPY --chown=appuser:appuser backend/migrations ./migrations
COPY --chown=appuser:appuser backend/alembic.ini ./
USER appuser
EXPOSE 8000
CMD ["sh", "-ec", "exec uvicorn app.asgi:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log"]
