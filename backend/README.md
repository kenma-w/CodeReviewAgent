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
uv run pytest
uv run ruff check .
uv run mypy app tests migrations
```

Real PostgreSQL tests create a temporary database with a random `cra_test_` name,
exercise upgrades, constraints, async reads, and downgrades, then remove only that
temporary database. They require a database role with `CREATEDB` permission (the
local Compose role has it):

```powershell
$env:RUN_POSTGRES_TESTS = '1'
uv run pytest
```

Use `uv run alembic current` and `uv run alembic check` to inspect migration state
and model parity. The API does not create database tables automatically.
