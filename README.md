# Code Review Agent

An AI-powered GitHub pull request reviewer for Python and JavaScript/TypeScript.
It explains actionable findings and tracks results for each reviewed commit in a
GitHub-inspired dashboard.

**[Live app](https://code-review-agent-pink.vercel.app)** | **[Offline demo](https://code-review-agent-pink.vercel.app/?demo=1)**

## Features

- GitHub sign-in and repository access checks.
- Manual reviews and optional automatic reviews for eligible pull request events.
- Findings grouped by file, with severity/category filters and feedback.
- Commit-specific history, progress tracking and visible coverage limitations.
- Settings for ignored paths, severity thresholds and GitHub publishing.
- Durable background jobs, bounded retries and failure recovery.

Reviews are advisory. The agent does not execute submitted code, apply fixes,
approve pull requests or merge changes. Selected code context is sent to Claude
for live analysis. The offline demo uses simulated data and needs no login or API credits.

## Stack

| Component | Technology |
| --- | --- |
| Frontend | React, JavaScript/JSX, Vite, CSS Modules, TanStack Query |
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Review workflow | LangGraph and the Anthropic SDK |
| Background processing | Celery, Redis and a PostgreSQL outbox |
| Storage | PostgreSQL |
| Hosting | Vercel frontend and Railway backend services |

## Local setup

Install Python 3.12, uv, Node.js 24 and Docker with Linux containers. Create a root
`.env` from `.env.example`, configure GitHub credentials and generate a random
`SESSION_SECRET` of at least 32 characters. Keep `CLAUDE_API_ENABLED=false` for
local development without provider calls.

From the repository root:

```powershell
docker compose up -d postgres redis
```

Start the backend:

```powershell
cd backend
uv sync --locked
uv run alembic upgrade head
uv run python -m app
```

Start the frontend in another terminal:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open [localhost:5173](http://localhost:5173), or add `?demo=1` for the offline demo.
API documentation is available at [localhost:8000/docs](http://localhost:8000/docs).

## GitHub App configuration

| Setting | Production URL |
| --- | --- |
| Homepage | `https://code-review-agent-pink.vercel.app` |
| User authorization callback | `https://code-review-agent-pink.vercel.app/api/v1/auth/github/callback` |
| Webhook | `https://api-production-740c3fe3.up.railway.app/api/v1/webhooks/github` |

Grant Metadata and Contents **read** access and Pull requests **write** access.
Subscribe to `pull_request`, `installation` and `installation_repositories`.
Use the same webhook secret in GitHub and the backend. Install the app on selected
personal repositories before requesting reviews.

## Deployment

Vercel serves `frontend/`. Set `RAILWAY_API_ORIGIN` to the Railway API's HTTPS origin.
Leave `VITE_API_BASE` unset or use `/api/v1` so login and API requests use Vercel's proxy.

`.railway/railway.ts` defines the API, worker, dispatcher, PostgreSQL and Redis.
Only the API needs a public domain. Both `FRONTEND_URL` and `PUBLIC_API_URL` use the
stable Vercel origin. Keep GitHub credentials, `SESSION_SECRET` and
`ANTHROPIC_API_KEY` in Railway variables. `GITHUB_PRIVATE_KEY` accepts the entire PEM
with actual line breaks; local Docker setups can use `GITHUB_PRIVATE_KEY_PATH`.

Production Claude analysis is enabled. Automated verification does not call Claude.
Frontend routes, the API proxy and database/Redis readiness have been verified.
Hosted login and live review/publication still need end-to-end verification;
review quality has not been measured against the labelled PR target.

## Checks

```powershell
# backend/
uv run ruff check .
uv run mypy app migrations

# frontend/
npm.cmd run lint
npm.cmd test
npm.cmd run build

# .railway/
npm.cmd run check
```

CI also builds the API image and checks startup with networking disabled.
Backend test sources are kept locally and excluded from Git. Secrets, dependencies,
caches and generated artifacts are excluded from Git and container build contexts.
