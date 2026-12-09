# Vercel frontend and Railway backend

This is the selected managed-host deployment. Configuration is committed; a live
URL is verified only after the connected hosting accounts finish deployment.
Claude is enabled in the Railway production definition at the user's request.
Automated checks use fake providers; deployment verification must not trigger
a real review or call the Claude API.

## Routing and GitHub login

Vercel serves `frontend/` and forwards `/api/*` to Railway. The browser always uses
the Vercel origin for authentication and API requests, so HTTP-only `SameSite=Lax`
cookies work without third-party cookies. Keep `VITE_API_BASE` unset or set to
`/api/v1`. `frontend/vercel.mjs` reads the non-secret build setting
`RAILWAY_API_ORIGIN`, which must be the Railway API's HTTPS origin without a path.
Vercel supports [programmatic JavaScript configuration](https://vercel.com/docs/project-configuration/vercel-ts)
and [external API rewrites](https://vercel.com/docs/routing/rewrites).

Set both backend `FRONTEND_URL` and `PUBLIC_API_URL` to the stable Vercel production
origin, such as `https://YOUR_PROJECT.vercel.app`. The latter is the browser-facing
API origin, even though Python runs on Railway. Use these GitHub App URLs:

| GitHub App field | URL |
| --- | --- |
| Homepage | `https://YOUR_PROJECT.vercel.app` |
| User authorization callback | `https://YOUR_PROJECT.vercel.app/api/v1/auth/github/callback` |
| Webhook | `https://YOUR_API.up.railway.app/api/v1/webhooks/github` |

Use the stable production origin for login. Preview domains are not automatically
trusted for authenticated requests. A preview needs a separate backend environment
and matching GitHub callback configuration before connected login can work there.

## Railway resources and secrets

`.railway/railway.ts` declares PostgreSQL, Redis, API, worker and dispatcher with
the [current Railway infrastructure workflow](https://docs.railway.com/infrastructure-as-code/reference).
The three application services build `backend/Dockerfile` using the repository
root as their build context. Only the API needs a public domain. Keep PostgreSQL,
Redis and background services private; do not add TCP proxies for the databases.
The API runs Alembic before deployment. Worker and dispatcher startup waits for
the current schema. Keep exactly one dispatcher replica.

Create these Railway shared variables in the production environment, then apply
their references through the definition. Enter actual secrets directly in Railway
or through the connected deployment tool; do not paste them into chat or Git.

| Shared variable | Value |
| --- | --- |
| `FRONTEND_URL` | Stable Vercel HTTPS production origin |
| `SESSION_SECRET` | A new random secret, at least 32 characters |
| `GITHUB_APP_ID` | GitHub App ID |
| `GITHUB_CLIENT_ID` | GitHub App OAuth client ID |
| `GITHUB_CLIENT_SECRET` | GitHub App OAuth secret |
| `GITHUB_PRIVATE_KEY` | Entire PEM with real line breaks |
| `GITHUB_WEBHOOK_SECRET` | Same secret as the GitHub webhook |
| `GITHUB_APP_SLUG` | App slug, currently `sameer-code-review-agent` |
| `ANTHROPIC_API_KEY` | Claude key; required because production analysis is enabled |

The private-key variable takes precedence over `GITHUB_PRIVATE_KEY_PATH`. Local
and Compose deployments can continue using the file path. Database and broker
URLs use private Railway service references. No production secrets are required
by Vercel; it needs only the Railway API origin for its proxy.

For local definition validation:

```powershell
cd .railway
npm.cmd ci
npm.cmd run check
```

With a Railway CLI already authenticated and linked to a **new, dedicated** project,
run `railway config plan` from the repository root and inspect the selected project,
environment, resources and any proposed deletions before `railway config apply`.
The local check does not provision cloud resources. For an existing project,
import and reconcile its state before applying this definition; omission of
existing resources from a full-project definition can propose their removal.

## Deployment order

1. Create/import the Vercel project from `kenma-w/CodeReviewAgent`, selecting
   **Root Directory: frontend**, Vite, Node 24 and production branch `main`.
   Record its stable production domain.
2. Create a dedicated Railway project, configure its shared variables and deploy
   the five resources from `.railway/railway.ts`. Deployment requires capacity
   on the hosting account; review Railway's quoted charges before accepting a
   paid plan. Keep `CLAUDE_API_ENABLED=true` as declared.
3. Generate a Railway public domain for `api`, targeting its `PORT`. Add that
   HTTPS origin as Vercel's `RAILWAY_API_ORIGIN` and redeploy Vercel. The frontend
   build configuration intentionally fails until this variable is set.
4. Update the GitHub App homepage, callback and webhook URLs from the table above.
5. Verify Railway readiness, Vercel root/deep links, GitHub login, repository
   discovery and logout. Do not request a review or open/update a PR as part of
   the deployment check, because production analysis is enabled.

The offline demo remains available at `https://YOUR_PROJECT.vercel.app/?demo=1`
and makes no backend/provider requests. Successful live Claude analysis,
publication and the labelled quality evaluation remain unverified by these checks.
Configure hosted backups and monitoring separately; the Docker backup utility
targets Compose and does not back up Railway's managed PostgreSQL service.
