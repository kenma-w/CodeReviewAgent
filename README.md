# AI-Powered GitHub Code Review Agent

An automated pull request review system that connects to GitHub repositories via a GitHub App, analyzes Python and JavaScript/TypeScript diffs using Claude, presents structured findings in a React dashboard, and publishes summaries and inline comments back to GitHub.

## Architecture

- **Backend API:** Python 3.12, FastAPI, Pydantic, SQLAlchemy 2.0 (Psycopg 3 async)
- **Background Processing:** Celery (Linux container) + Redis + PostgreSQL outbox pattern (Psycopg 3 sync)
- **Workflow & AI:** LangGraph + Anthropic Python SDK (Claude structured outputs + prompt caching)
- **Frontend:** React (JSX), Vite, CSS Modules (GitHub Primer-inspired UI), TanStack Query, React Router, Zod
- **Infrastructure:** Docker Compose (frontend, API, PostgreSQL, Redis, Linux worker and dispatcher)

## Preview without API calls

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open [the offline demo](http://localhost:5173/?demo=1). It simulates queued,
running and completed reviews, findings, feedback and settings entirely in the
browser. It needs no backend, GitHub login or API credits. Demo changes reset on
reload; select **Exit demo** to return to the connected app.

Live Claude calls are disabled by default with `CLAUDE_API_ENABLED=false`.
Keep that setting while building and running mocked tests. Live tests are deferred
until the user confirms credits are available; nothing retries automatically on
the next day.

## Local development

Start dependencies from the repository root:

```powershell
docker compose up -d postgres redis
```

Copy `.env.example` to `.env` if needed and generate a session secret as described
in the template. Then run the backend:

```powershell
cd backend
uv sync --locked
uv run alembic upgrade head
uv run python -m app
```

The API serves [Swagger UI](http://127.0.0.1:8000/docs),
[liveness](http://127.0.0.1:8000/health/live), and
[readiness](http://127.0.0.1:8000/health/ready). The launcher selects a
Psycopg-compatible event loop on Windows.

Start the frontend in a second terminal:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

The frontend uses **JavaScript/JSX**, CSS Modules, and GitHub-inspired light/dark
tokens. This overrides the PRD's TypeScript suggestion.

## Status

The MVP includes the implementation for steps **15–24**: LangGraph analysis,
Celery jobs, durable scheduling/recovery, webhook triggers, the JSX dashboard,
manual reviews, findings, settings, feedback, and separate GitHub publication.
These paths are verified with mocked providers and disposable PostgreSQL databases.
CI, local evaluation tooling and Docker deployment files are included.

Real GitHub ping, login and repository access were verified earlier. The
[demo PR](https://github.com/kenma-w/skills-introduction-to-github/pull/4) remains
available, but successful live Claude analysis and end-to-end publication are
deferred. The 50-PR quality evaluation and hosted deployment have **not** been
completed. See the [MVP guide](docs/mvp.md), [quality evaluation](docs/quality-evaluation.md),
[database development notes](docs/development.md), and
[earlier milestone record](docs/steps-10-14.md).

Database dump and restore-check commands are in the [backup guide](docs/backups.md).
The [production setup guide](docs/deployment.md) covers the separate HTTPS stack,
health checks and remaining deployment acceptance work.

The selected hosting setup is [Vercel for the frontend and Railway for the backend](docs/vercel-railway.md).
Its production definition enables Claude; verification still uses fake providers
and never triggers a paid review. Local development remains disabled by default.
