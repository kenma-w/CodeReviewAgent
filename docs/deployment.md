# Production deployment setup (step 26)

The selected managed-host route is now [Vercel plus Railway](vercel-railway.md).
That production definition enables Claude at the user's request; all automated
verification remains mocked. The Compose instructions below describe the
alternative server deployment and retain their paused-analysis default.

The production Compose configuration is prepared and validated locally. No public
deployment or live-provider demonstration has been performed. Paid calls remain
disabled by default. Step 26's final acceptance test is still pending.

## One web service for the dashboard and API

`deploy/Dockerfile.web` builds the JSX dashboard and Python API into one non-root
image. This is an alternative to separate frontend/proxy containers for hosts
that provide HTTPS, or for a temporary tunnel. It does not include PostgreSQL,
Redis, the worker or dispatcher; those remain separate services.

```sh
docker build -f deploy/Dockerfile.web -t codereviewagent-web .
```

Set the same production secrets and database/broker connections as below, keep
`CLAUDE_API_ENABLED=false`, and set `FRONTEND_URL` and `PUBLIC_API_URL` to the same
public HTTPS origin. The image accepts the host's `PORT` environment variable
(default 8000) and sets `FRONTEND_DIST_PATH=/app/frontend`. Apply migrations before
starting workers. Deep dashboard links work after a reload; missing API routes
and assets still return errors. No environment files or private keys are copied
into the image.

For native operation, build `frontend/` and set `FRONTEND_DIST_PATH` to the absolute
path of `frontend/dist` before starting the API. Leaving the variable unset keeps
the existing separate frontend setup. A tunnel URL is temporary and requires the
local services to stay running; it does not satisfy persistent hosted deployment.

CI builds this image and runs `deploy/check_web.py` inside it with networking
disabled and fake settings. This verifies process startup, the non-root user,
dashboard deep links, API routing and paused analysis. It does not verify a hosted
database, GitHub login or a public deployment.

## Server configuration

Use a Linux server with Docker Compose and a domain pointing to it. The production
stack publishes only the Caddy proxy on ports 80/443; API, frontend, PostgreSQL and
Redis have no host ports. Caddy handles HTTPS and renewal when the domain and
network are configured, following its [automatic HTTPS requirements](https://caddyserver.com/docs/automatic-https).

On the server, copy `deploy/production.env.example` to `.env.production` at the
repository root. Set the domain, certificate contact email, GitHub App credentials
and private-key path. Generate separate hexadecimal values for `POSTGRES_PASSWORD`
and `SESSION_SECRET`; hexadecimal avoids URL escaping in the database connection
string. Do not reuse the template values. Keep `CLAUDE_API_ENABLED=false`.

The backend image runs as UID 1000. The private-key file must be readable by that
user; mount it read-only and restrict host permissions. Keep `.env.production`
private. Neither file belongs in Git or image builds.

Configure the GitHub App with:

- Callback URL: `https://YOUR_DOMAIN/api/v1/auth/github/callback`
- Webhook URL: `https://YOUR_DOMAIN/api/v1/webhooks/github`
- The same webhook secret as the production environment file.

The stack supplies the frontend/API origins from `APP_DOMAIN`. Production startup
requires HTTPS origins, a generated session secret and GitHub credentials. Claude
credentials are required only when live analysis is explicitly enabled, allowing
the app to run while paid testing is paused.

## Validate before starting

From the repository root on the server:

```sh
docker compose --env-file .env.production -f compose.production.yaml config --format json |
  python deploy/check_config.py --expect-analysis-paused
```

This checks public ports, health checks, backend origins, read-only key mounts and
the disabled-analysis flag without printing resolved environment values. Avoid
printing the full resolved Compose configuration, which contains secrets.

When server configuration is ready, the deployment command is:

```sh
docker compose --env-file .env.production -f compose.production.yaml up --build -d
docker compose --env-file .env.production -f compose.production.yaml ps
```

The production project has its own name and volumes, separate from local
development. API startup applies migrations before worker/dispatcher startup. The
proxy waits for API/frontend readiness. Visit `https://YOUR_DOMAIN/health/live`
and the app, then verify login and installed repository access separately. These
connected checks use GitHub; they do not require enabling Claude.

## Operations

All services restart on process exit and have bounded Docker log files. API,
frontend, worker, dispatcher, PostgreSQL and Redis have health checks. The worker
check uses a broker ping to that worker; dispatcher checks its beat process. Docker
marks failed checks unhealthy; configure an external monitor for alerts and any
automatic remediation. Process checks do not prove that scheduling is progressing.
Monitor queue age, stuck review/publication states and application error logs too.

Uvicorn/nginx access logs are disabled. API logs include paths and correlation IDs;
dependency failures omit exception messages. Caddy runtime logs remove request
URIs/headers so OAuth query values do not appear on upstream errors. The proxy
sets browser security headers and routes `/api/*` directly to the API.

Back up before upgrades and verify restoration periodically. From `backend/`:

```sh
uv run python -m app.backup --compose-file ../compose.production.yaml --env-file ../.env.production create ../backups/production-before-upgrade-001.dump
uv run python -m app.backup --compose-file ../compose.production.yaml --env-file ../.env.production restore-check ../backups/production-before-upgrade-001.dump
```

See [the backup guide](backups.md) for private storage and restore behavior.
Retain a matching code revision, migration revision and separate secret backup.
Choose off-machine retention and alerting before treating the deployment as ready.
Do not remove database volumes during an upgrade or roll back schemas against
valuable data without a tested recovery plan.

## Verification and remaining acceptance

CI validates the production topology and Caddy syntax. A container with networking
disabled forces an upstream error and checks that OAuth query values are removed
from proxy logs. These checks do not obtain certificates or deploy services.

Still pending: selecting/configuring the server and domain, public HTTPS, backup
scheduling/storage, monitoring alerts, the real labelled quality evaluation, and
an explicitly authorized live PR analysis/publication through the hosted stack.
