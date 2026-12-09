# Backend milestone: steps 10–14

The backend implementation is present and automated tests cover the acceptance
cases below. GitHub OAuth login, session creation, installation tokens and current
repository access have been verified live. The real demo PR was created and fetched
successfully. Claude rejected the analysis because the API organization needs
credits, so step 14's successful live acceptance check remains pending.

| Step | Implemented behavior |
| --- | --- |
| 10 | GitHub OAuth with PKCE and one-time browser-bound state; server-side sessions; logout and CSRF checks; personal repository authorization. |
| 11 | RS256 App JWTs, cached installation tokens, user/installation token separation, bounded pagination, timeouts, response-size limits and transient retries. |
| 12 | Python and JS/JSX/TS/TSX diff normalization, renamed/deleted file mapping, ignored paths, bounded context and explicit incomplete coverage. |
| 13 | Pydantic severity/category schemas; strict numeric ranges; path, side and actual changed-line validation; duplicate filtering. |
| 14 | One-file Claude structured output, prompt caching, token usage, immutable commit/configuration snapshots, persisted findings and coverage. |

## Start and sign in

From `backend/`:

```powershell
uv sync --locked
uv run alembic upgrade head
uv run python -m app
```

Open <http://localhost:8000/api/v1/auth/github/start> in your browser and approve
the app. GitHub redirects back to the registered callback, creates a server-side
session, and sends the browser to the frontend. The JSX frontend is still a starter;
its signed-in product screens belong to step 19. You can inspect your session at
<http://localhost:8000/api/v1/me> and repositories at
<http://localhost:8000/api/v1/repositories>. Use `localhost` consistently for login
and subsequent browser requests so the host-only session cookie matches.

The repository list refreshes verified installation access. The MVP supports
personal installations owned by the signed-in GitHub user. Organization
installations are excluded. A local installation ID alone never grants access.
Every PR/review read rechecks current user access through GitHub, including removal
or suspension. GitHub repository operations use separate installation tokens.

Opaque session tokens are hashed in PostgreSQL; GitHub user tokens are encrypted
using a purpose-specific key derived from `SESSION_SECRET`. Cookies are HTTP-only,
SameSite=Lax and Secure for HTTPS/production. Local HTTP development uses a
non-Secure cookie. Sessions expire at the earlier of `SESSION_HOURS` and the GitHub
user token's lifetime. Sign in again after expiry; refresh tokens are not retained.
Deploy frontend/API on the same site with HTTPS. Rotating `SESSION_SECRET`
invalidates existing encrypted credentials.

For logout, fetch `csrf_token` from `/api/v1/me` and send it as `X-CSRF-Token` on
`POST /api/v1/auth/logout`. Browser mutation requests must originate from the
configured frontend or API origin. Credentials, OAuth query parameters and private
source are excluded from application/SDK logs.

## Analyse one PR file

The app must be installed on the selected personal repository. Configure
`ANTHROPIC_API_KEY` and `CLAUDE_MODEL` in the root `.env`. This command sends the
selected file's diff and bounded code context to Claude:

The current default is `claude-sonnet-5-5`. The old `claude-sonnet-4-5` setting
returned `404` during live validation and was updated along with `.env.example`.

```powershell
uv run python -m app.review_one --repository OWNER/REPOSITORY --pr 1 --file path/to/file.py --allow-code-upload
```

This is a local operator command using the configured App credentials, not a
dashboard action. It does not create commits, execute submitted code, run repository
tests, approve/merge PRs, or publish GitHub comments. Each invocation creates a new
attempt tied to the exact base/head SHAs and a configuration snapshot.

The command prints a review UUID, state, coverage, token usage and a safe error code.
After login and visiting `/api/v1/repositories` to verify your installation, inspect:

```text
http://localhost:8000/api/v1/reviews/REVIEW_UUID
http://localhost:8000/api/v1/reviews/REVIEW_UUID/findings
```

These links require your own logged-in browser session; they are not public report
links. The GitHub PR link shows the fixture being analysed. Findings remain local
until GitHub publishing is implemented in step 23.

## Coverage and limits

The milestone analyses one explicitly selected file. Other eligible files are
marked `single_file_milestone` and the run becomes `partial`. Unsupported or
intentionally ignored files have explicit skip reasons. Missing/truncated patches,
oversized files, unavailable commit content and invalid locations never silently
become a clean, complete review. Closed/draft PRs are skipped. Base/head changes
during ingestion or analysis produce a superseded result.

Limits include the configured eligible-file and changed-line counts, 1 MiB for a
retrieved context file, `REVIEW_MAX_CONTEXT_BYTES` for the model input data, and
`REVIEW_MAX_OUTPUT_TOKENS` for output. GitHub pages are limited to 8 MiB per response
and 32 MiB per pagination operation. Provider calls use bounded retries and an
overall analysis timeout. Exact input-token/cost budgets and worker concurrency
limits remain for step 24.

Model JSON is validated again by Pydantic, then checked against the reviewed
file's real diff paths, sides and changed lines. A finding range must stay within
one represented diff region and include at least one changed line. No model tools
are supplied. Code, comments and PR descriptions are treated as untrusted data.

Findings, coverage, token usage and the terminal state are committed together.
No raw source snippets are stored in this milestone. Failure codes distinguish
invalid output, invalid locations, unavailable content, authentication failures,
rate limits and unavailable models without echoing provider response bodies.

## Verification and live demonstration

```powershell
$env:RUN_POSTGRES_TESTS = '1'
uv run pytest
uv run ruff check .
uv run mypy app tests migrations
uv run alembic check
```

Tests use disposable PostgreSQL databases, mocked GitHub HTTP transports and the
real Anthropic SDK over a mocked transport. They cover cross-user repository and
finding isolation, revocation, expired/replayed OAuth state, expired sessions,
CSRF/logout, pagination/token handling, invalid diffs and findings, and seeded
defect persistence across completed/partial/failed/skipped/superseded outcomes.

Automated verification: **93 tests passed** with PostgreSQL integration enabled;
Ruff, strict Mypy and Alembic schema checks passed.

Live checks on 2026-12-09:

- GitHub OAuth completed; the user confirmed `/api/v1/me` returned their username.
- The saved GitHub user credential verified one installation and 13 personal
  repositories, including the demo repository. User tokens stayed internal.
- Created [demo PR #4](https://github.com/kenma-w/skills-introduction-to-github/pull/4)
  on branch `codex/step14-review-demo-20261209`. The sole added file is
  `review-agent-demo/average.py`; existing repository files and the default branch
  were not changed. The PR remains unmerged.
- Fetched commit `f0cb39fccd8e95167c98e90a29ff435da6d48e96`, normalized its patch,
  retrieved exact-commit content and rechecked the PR snapshot before Claude.
- Claude returned a billing/credit-balance error. Run
  `0724b3af-253d-4b27-97c8-c156b8bb6ae8` was persisted as `failed`, with
  `claude_billing_required`, one file fetched, zero analysed and one failed.
  No findings or successful token usage were invented.

With your logged-in browser, inspect the saved run:

<http://localhost:8000/api/v1/reviews/0724b3af-253d-4b27-97c8-c156b8bb6ae8>

The remaining acceptance check is a successful Claude analysis and persisted
finding for the seeded empty-input defect. Configure API credits in the
[Claude Console Billing page](https://platform.claude.com/settings/billing), then
retry the explicit operator command:

```powershell
uv run python -m app.review_one --repository kenma-w/skills-introduction-to-github --pr 4 --file review-agent-demo/average.py --allow-code-upload
```

The retry creates a new attempt and preserves the failed run. See
[Claude API billing](https://support.claude.com/en/articles/8977456-how-do-i-pay-for-my-claude-api-usage)
for credit setup. GitHub comment publication remains step 23; the demo result is
stored locally at this milestone.

LangGraph, Celery, durable scheduling, automatic webhook triggers and the product
dashboard remain subsequent steps. Webhook events other than ping are still
explicitly ignored at this milestone.
