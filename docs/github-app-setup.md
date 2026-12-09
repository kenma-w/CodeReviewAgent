# GitHub App setup (step 9)

The backend endpoint is implemented at `POST /api/v1/webhooks/github`. It validates
HMAC-SHA256 against the original request bytes, rejects invalid signatures and
malformed JSON, and acknowledges authenticated ping events. Other events currently
return `202` with `status: ignored`; persistence, deduplication and automatic review
triggers arrive in steps 17–18. No Claude calls happen in this endpoint.

Step 9's real signed GitHub ping has succeeded. The instructions below remain a
reference for configuring another environment. Backend steps 10–14 and their live
acceptance checks are documented in [the milestone guide](steps-10-14.md).

## 1. Configure a webhook secret

Generate a random value locally, using the backend environment:

```powershell
cd D:\CodeReviewAgent\backend
uv run python -c "import secrets; print(secrets.token_hex(32))"
```

Put the generated value in the repository-root `.env` as `GITHUB_WEBHOOK_SECRET`.
Use that exact same value in the GitHub App's webhook secret field. Keep credentials
in `.env` or a secret manager rather than in chat or committed files.

## 2. Start the API and a development tunnel

```powershell
# From backend/, keep this terminal running
uv run python -m app
```

Install the tunnel tool once on Windows:

```powershell
winget install --id Cloudflare.cloudflared --exact --source winget
```

Close and reopen PowerShell after installation, then verify `cloudflared --version`.
If it is still not recognized, restart the editor that hosts the terminal so it
loads the updated PATH. Alternatively use [Cloudflare's Windows downloads](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/).

If Winget reports it is already installed but the command is not recognized, use
the installed executable directly without waiting for the terminal's PATH to refresh:

```powershell
& 'C:\Program Files (x86)\cloudflared\cloudflared.exe' --version
& 'C:\Program Files (x86)\cloudflared\cloudflared.exe' tunnel --url http://127.0.0.1:8000
```

In a second terminal, run an HTTPS tunnel to port 8000:

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

Use the HTTPS hostname printed by the tunnel as `<tunnel-host>` below. A Quick
Tunnel hostname changes when it restarts, so update the GitHub webhook URL then.
Leave the tunnel running while testing. See [Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/).

## 3. Register the GitHub App

Open GitHub **Settings → Developer settings → GitHub Apps → New GitHub App**.
See [GitHub's registration guide](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app).

Use these project settings:

| Field | Value |
| --- | --- |
| Name | A unique name you choose |
| Homepage URL | Your project repository URL |
| Callback URL | `http://localhost:8000/api/v1/auth/github/callback` |
| Expire user authorization tokens | Leave enabled |
| Webhook Active | Enabled |
| Webhook URL | `https://<tunnel-host>/api/v1/webhooks/github` |
| Webhook secret | Same value as `GITHUB_WEBHOOK_SECRET` in `.env` |
| SSL verification | Enabled |
| Repository → Metadata | Read-only |
| Repository → Contents | Read-only |
| Repository → Pull requests | Read and write |
| Events | Pull request; installation and installation-repository events are delivered automatically |
| Installation availability | Only on this account for the personal-repository MVP |

The login callback is implemented in step 10. Keep
`PUBLIC_API_URL=http://localhost:8000` and `FRONTEND_URL=http://localhost:5173`
for local dashboard development. The HTTPS tunnel here is for incoming webhooks.

## 4. Save credentials and install on a test repository

After registration, copy the App ID and Client ID to `.env`. Open **Credentials**
in the GitHub App's sidebar to generate a client secret and an RSA private key,
then populate:

```dotenv
GITHUB_APP_ID=<app-id>
GITHUB_CLIENT_ID=<client-id>
GITHUB_CLIENT_SECRET=<client-secret>
GITHUB_PRIVATE_KEY_PATH=C:/path/to/downloaded-private-key.pem
```

Use an absolute private-key path so startup is independent of the current directory.
Choose **Install App**, select your account, and grant access only to a test
repository. Restart the API after changing `.env`.

For step 14, also populate `ANTHROPIC_API_KEY` in `.env`. Live Claude validation is
a separate, explicit provider check; automated tests will use mocked responses.

## 5. Verify a real ping

In the GitHub App settings, open **Advanced → Recent Deliveries**. Select the
`ping` delivery and redeliver if needed. The response must be `200` and contain:

```json
{"status":"ok","event":"ping","delivery_id":"<github-delivery-uuid>"}
```

A `403` means the signature is missing or does not match; a `500` with
`configuration_error` means the running API has no webhook secret. A timeout
usually means the API or tunnel is not running. Signature rules follow
[GitHub's validation guide](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries).

When configured, tell the agent the setup is ready and provide the public tunnel
URL and test repository name. The credentials stay in `.env`. It can then verify
the setup and continue through login, PR ingestion and the first Claude analysis.
