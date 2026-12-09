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
deferred. The 50-PR quality evaluation has not been completed.

## Hosted application

- Frontend: https://code-review-agent-pink.vercel.app
- Offline demo: https://code-review-agent-pink.vercel.app/?demo=1
- API readiness: https://api-production-740c3fe3.up.railway.app/health/ready

Vercel hosts `frontend/`; Railway hosts the API, worker, dispatcher, PostgreSQL
and Redis. `.railway/railway.ts` defines the backend infrastructure. Production
Claude is enabled at the user's request. Verification uses fake providers and
does not trigger paid reviews. Public frontend routes, the API proxy and database/
Redis readiness have passed. Deployed GitHub login still requires the App URLs
below to be configured and verified.

Vercel's `RAILWAY_API_ORIGIN` points to the Railway HTTPS API origin. Keep
`VITE_API_BASE=/api/v1` (or unset) so browser requests use Vercel's proxy. Railway's
`FRONTEND_URL` and `PUBLIC_API_URL` both use the stable Vercel frontend origin;
this keeps secure HTTP-only cookies on the browser's domain.

Set the GitHub App homepage to the frontend URL, the user authorization callback
to `https://code-review-agent-pink.vercel.app/api/v1/auth/github/callback`, and the
webhook to `https://api-production-740c3fe3.up.railway.app/api/v1/webhooks/github`.
Use the configured webhook secret. Repository permissions are Metadata/Contents
read and Pull requests write; subscribe to pull requests, installation and
installation repositories events.

Production secrets stay in Railway variables. `GITHUB_PRIVATE_KEY` accepts a PEM
with actual line breaks; local/Compose operation can use `GITHUB_PRIVATE_KEY_PATH`.
Never put credentials in frontend variables. Configure hosted backups and
monitoring separately. `python -m app.backup --help` describes the local Compose
backup utility; it does not back up Railway's managed database.

`docs/` and `deploy/` are local-only directories excluded from Git and image
contexts. CI helpers live in `.github/scripts/`. The optional server stack uses
`compose.production.yaml`, `.env.production.example` and `frontend/Caddyfile`.
