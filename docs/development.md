# Development and implementation status

The MVP implementation now includes steps 15–24, the JSX product UI, CI, offline
evaluation tooling and Docker deployment files. See [the current MVP guide](mvp.md)
for running instructions and acceptance limits. These notes describe the database
foundation; the earlier step-14 record is retained in [steps-10-14.md](steps-10-14.md).

## Database foundation (step 8)

`backend/app/db/base.py` defines shared SQLAlchemy metadata. Models in
`backend/app/models/core.py` work with both the async API sessions and synchronous
worker/migration sessions. Routes belong in `api/`, business logic in `services/`,
external clients in `integrations/`, and orchestration in `workflows/`.

The first migration, `0001_initial`, creates:

| Table | Purpose and constraints |
| --- | --- |
| `users` | Unique GitHub user ID and username. |
| `installations` | Unique GitHub installation ID, owner identity, active flag. |
| `repositories` | Unique GitHub repository ID, installation reference, owner/name and visibility. |
| `pull_requests` | Unique repository/PR number, state, draft flag, latest base/head commit. |
| `review_runs` | Commit-specific analysis state, configuration/prompt version, model, attempt, usage and coverage. |

Internal IDs are UUIDs; external GitHub IDs are `BIGINT`. Timestamps include time
zones. Foreign keys are indexed, with database cascades from installations through
repositories, PRs, and runs. Deactivating an installation uses the `active` flag;
deleting one physically removes its dependent records. User identities are separate
from installations and do not grant repository access. Verified access and sessions
are part of step 10.

Runs support `queued`, `running`, `completed`, `partial`, `failed`, `skipped`, and
`superseded`. A unique `(pull_request_id, head_sha, config_version, attempt)` key
reserves attempt 1 for the first logical run and permits explicit reruns with later
attempts. Atomic run scheduling and duplicate-task protection use the step-17 outbox.
Usage and coverage use JSONB; assign a new dictionary when updating these columns.
`updated_at` is maintained by SQLAlchemy updates, not by a database trigger.

Migration `0002_auth_findings` adds one-time OAuth states, hashed application
sessions, verified installation access, per-file coverage, findings and configuration
snapshots. Migration `0003_jobs` adds settings, feedback, durable webhook records,
publication attempts, the outbox, leases, and expiring source snippets. The models
and all migrations are checked for parity on disposable databases. Migration
`0004_publication_leases` adds publication ownership and bounded crash recovery.

## Migration workflow

Run from `backend/`, with the root `.env` configured:

```powershell
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

Alembic uses a synchronous Psycopg 3 connection and the same models as FastAPI.
Database credentials come from settings, not `alembic.ini`. Both `postgresql://`
and `postgresql+psycopg://` configuration values select the installed Psycopg 3 driver.

To change the schema, edit the models, generate a new revision, and review its SQL:

```powershell
uv run alembic revision --autogenerate -m "Describe schema change"
uv run alembic upgrade head
uv run alembic check
```

Downgrades remove the data in affected tables. Exercise them only on disposable
databases; do not edit an already applied migration to change a deployed schema.
The API does not create tables on startup: migrations are an explicit setup step.

## Verification

The normal backend suite runs without PostgreSQL or Redis and skips the opt-in
PostgreSQL test. Set `RUN_POSTGRES_TESTS=1` to include it. It creates a fresh random
database using the configured database credentials, checks migration/model parity,
inserts a full repository/PR/run chain, checks uniqueness/status/foreign-key rules,
reads the same run through an async API session, and verifies downgrade/re-upgrade.
It never runs a downgrade against the configured application database.

```powershell
# backend/
$env:RUN_POSTGRES_TESTS = '1'
uv run pytest
uv run ruff check .
uv run mypy app tests migrations

# frontend/ in a separate terminal
npm.cmd test
npm.cmd run lint
npm.cmd run build
```

`npm.cmd` works with PowerShell installations that prohibit `.ps1` scripts. The
backend launcher `uv run python -m app` creates a Psycopg-compatible event loop
before Uvicorn loads the application, including when reload is disabled.

## Deferred live verification

The December 10, 2026 audit reproduced and fixed a missing LangGraph branch for
blocked providers (`KeyError: 'summary'`). Billing, authentication, permission,
disabled-provider and unavailable-model errors now reach the summary stage,
preserve completed file results and skip the remaining files. Ten regression cases
use fake providers, including failures after a successful file.

The updated suite passed 150 tests with PostgreSQL integration enabled (the
opt-in Docker backup test was skipped). Frontend unit tests, lint, build and both
desktop/mobile browser tests passed. The combined dashboard/API image built and
passed its network-disabled startup check. These results are separate from live
quality and deployment acceptance.

Step 9's signed GitHub ping and step 10's real OAuth login have been verified.
The implemented MVP has automated coverage with mocked providers and real local
PostgreSQL persistence. Successful live Claude analysis, review publication,
50-PR quality evaluation and a hosted demonstration remain deferred. Keep
`CLAUDE_API_ENABLED=false` until live testing is explicitly authorized again.
