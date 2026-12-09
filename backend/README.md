# Backend

FastAPI API, LangGraph review workflow, SQLAlchemy models, Alembic migrations, and Celery background workers.

## Setup

```powershell
uv sync --locked
uv run alembic upgrade head
uv run python -m app
```

Configuration loads from the repository-root `.env`, independently of the current
directory. Start PostgreSQL and Redis with the root `compose.yaml` first.

Use `uv run python -m app` on Windows so Uvicorn creates the Selector event loop
required by Psycopg. For hot reload:

```powershell
uv run uvicorn app.asgi:app --reload --loop app.core.event_loop:create_event_loop
```

## Checks

```powershell
uv run ruff check .
uv run mypy app migrations
```

Backend test sources are maintained locally and excluded from the Git repository.

Use `uv run alembic current` and `uv run alembic check` to inspect migration state
and model parity. The API does not create database tables automatically.
