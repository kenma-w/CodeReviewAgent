# MVP implementation and local operation

The frontend uses JavaScript/JSX and GitHub-inspired CSS Modules. Paid Claude calls
are disabled by default and in the current local environment. No live retry is
scheduled for tomorrow; the user must confirm when credits are available.

## Build-plan status

| Steps | Implementation and verification |
| --- | --- |
| 8–13 | Migrations, signed webhooks, GitHub OAuth/access checks, REST client, diffs and finding validation. Earlier real GitHub setup succeeded. |
| 14 | One-file analysis and persistence tested with mocked Claude. Earlier live attempt failed for insufficient credits. |
| 15 | LangGraph snapshot, filters, bounded context, analysis, validation retry and summary. |
| 16–17 | ID-only Celery tasks, transactional outbox, leases, global concurrency cap and recovery. Worker/checkpoint execution and broker failure tests use local PostgreSQL and fake integrations. |
| 18 | Automatic eligible PR triggers. New commits, drafts, closures and installation/repository removal cancel obsolete work. |
| 19–22 | Onboarding, repositories, dashboard, manual reviews/progress, grouped findings, filters, snippets, feedback and versioned settings. Desktop/mobile browser tests use simulated data. |
| 23–24 | Separate COMMENT publishing, exact-commit/location checks, timeout reconciliation, limits, per-file checkpoints and partial recovery. Provider calls are mocked. |
| 25 | CI and offline scoring tool implemented. Real 50-PR quality evaluation and measured precision are pending. |
| 26 | Container images, production HTTPS configuration, health checks, log limits and tested backup/restore tooling are prepared. Hosted deployment, operational configuration and deployed live demonstration are pending. |

## Offline preview

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open <http://localhost:5173/?demo=1>. This mode needs no backend, login or API key.
The banner identifies simulated data. Navigation, review progress, findings,
feedback and settings work locally; state resets on reload. **Exit demo** returns
to the connected app. Connected login/repository listing uses GitHub's API.

## Full local stack

Configure the root `.env` from `.env.example` without overwriting existing secrets.
Set a generated `SESSION_SECRET` and the real GitHub private-key file path. Keep
`CLAUDE_API_ENABLED=false`. Compose mounts the key read-only; keys and environment
files are excluded from image build contexts. Stop native API/Vite processes on
ports 8000/5173 before running:

```powershell
docker compose up --build -d
docker compose ps
```

Services are `frontend`, `api`, `worker`, `dispatcher`, `postgres` and `redis`.
API startup applies migrations before readiness. Worker/dispatcher wait for API
readiness. Celery runs in Linux; beat schedules outbox/recovery tasks executed by
the worker. Compose overrides database/broker hosts with container service names.
The frontend is available on <http://localhost:5173> and API docs on
<http://localhost:8000/docs>.

For native development, run only `docker compose up -d postgres redis`, then
`uv run alembic upgrade head` and `uv run python -m app` from `backend/`.
The Windows launcher selects a Psycopg-compatible event loop. Run Vite separately;
it proxies `/api` to the local API.

This configuration binds services to loopback for local development. A hosted
deployment still needs an HTTPS reverse proxy, production origins/secrets,
database backups and restore checks, monitoring and the live acceptance test.
Set `APP_ENV=production` and HTTPS frontend/API origins for deployment. Keep
database and Redis private.

The separate [production deployment guide](deployment.md) uses
`compose.production.yaml`: only the HTTPS proxy exposes host ports, backend
services use HTTPS origins, and live analysis remains paused by default.

[Database backup tooling](backups.md) now supports custom-format dumps and a real
restore check in a disposable database. A synthetic-data round trip passed locally.
Backup schedules, off-machine retention and hosted monitoring remain to configure.

## Stored state and recovery

PostgreSQL is authoritative; Redis carries IDs only. One transaction saves a run
and outbox intent. Locked dispatch with backoff, run leases and database uniqueness
handle duplicate deliveries and broker outages. Explicit reruns create a new
attempt; each run stores immutable commit/configuration snapshots.

Workers checkpoint validated files and token usage. Recovery resumes remaining
files while retaining finding IDs and feedback. Stale leases recover after five
minutes, with at most three crash recoveries. Failures after usable results become
`partial`, and incomplete coverage stays visible. Source snippets expire after
14 days and reconciliation purges them; findings/history remain stored. Submitted
repository code is never executed.

Automatic review and publishing preferences default to false. With
`CLAUDE_API_ENABLED=false`, manual live review requests are rejected before GitHub
ingestion and automatic analysis intents stay in the outbox. Inspect queued work
before explicitly enabling analysis later: existing intents may then run.

Publishing has its own status, fixed marker and stored GitHub review ID. Ambiguous
POST responses are reconciled before retrying. If the marker cannot be found,
publication remains `uncertain` for inspection rather than risking duplicate
comments. Outdated/draft/closed PRs are withheld; reviews use advisory COMMENT.

Publication workers also use database leases. `preparing` means preflight reads
have not submitted a review; `publishing` is committed immediately before the POST.
Interrupted submissions enter `reconciling` before any further action. A transient
preflight failure is safely retryable, while an unknown POST outcome is never
blindly repeated. Stalled publication tasks recover at most three times and
revoked access produces an explicit result instead of leaving the UI queued.
Migration `0004_publication_leases` adds this ownership and recovery state.

## Checks without live providers

```powershell
# backend/
$env:RUN_POSTGRES_TESTS = '1'
uv run pytest -q
uv run ruff check .
uv run mypy app tests migrations
uv run alembic check

# frontend/
npm.cmd test
npm.cmd run lint
npm.cmd run build
npm.cmd exec -- playwright test
```

Database tests create/remove only random `cra_test_` databases and require a local
role with `CREATEDB`. Every GitHub/Claude integration transport is fake. Browser
tests block `/api/` and external requests, exercise the demo, and check mobile
overflow. Windows uses installed Chrome; Linux CI installs Playwright Chromium.
GitHub Actions runs backend/frontend checks and integration tests with fake
credentials. Live quality evaluation follows [quality-evaluation.md](quality-evaluation.md).

Latest local verification: **138 backend tests** (including a real disposable
backup/restore), **4 frontend tests**, and **2 offline browser tests** passed.
Ruff, strict mypy (81 source files), frontend
lint, production frontend build and Alembic schema parity passed. API/frontend
Docker images built successfully. The Linux API image also passed non-root import,
read-only key mount and four-task Celery registration checks with Claude disabled.
Production topology, Caddy validation and network-isolated OAuth log privacy checks
also passed locally. Live model quality and hosted deployment remain unverified.
